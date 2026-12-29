"""Provedor LLM local quantizado com carregamento sob demanda (lazy) em CPU.

Ordem de preferência (otimizada para Intel i5 10ª gen, 8 GB RAM, Windows 11):
1. Subprocesso oficial `llama-server.exe` (ggml-org/llama.cpp):
   - Dispatch automático de instruções CPU (evita crash 0xc000001d).
   - Ao descarregar (unload), o Windows recupera 100% da RAM (~1.0 GB) imediatamente.
2. Fallback `llama-cpp-python` em processo (caso `llama-server.exe` não esteja instalado).
"""

from __future__ import annotations

import logging
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from host.core.brain.config import DEFAULT_LLM_MODELS_DIR, BrainConfig
from host.core.config import PROJECT_ROOT

logger = logging.getLogger("jarvis.host.brain.llm")

DEFAULT_LLAMA_SERVER_EXE = PROJECT_ROOT / "host" / "models" / "llama_cpp" / "llama-server.exe"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def list_installed_llm_models(models_dir: Path = DEFAULT_LLM_MODELS_DIR) -> list[dict[str, Any]]:
    if not models_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for gguf in sorted(models_dir.glob("*.gguf")):
        items.append(
            {
                "filename": gguf.name,
                "path": str(gguf),
                "size_mb": round(gguf.stat().st_size / (1024 * 1024), 1),
            }
        )
    return items


class LlamaCppProvider:
    """Gerencia o ciclo de vida do modelo local GGUF respeitando os 8 GB de RAM."""

    def __init__(
        self,
        models_dir: Path = DEFAULT_LLM_MODELS_DIR,
        server_exe: Path = DEFAULT_LLAMA_SERVER_EXE,
    ) -> None:
        self.models_dir = models_dir
        self.server_exe = server_exe
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[Any] | None = None
        self._server_port: int | None = None
        self._llm: Any = None
        self._loaded_file: str | None = None
        self._backend: str | None = None
        self._last_used_monotonic: float = 0.0

    def has_server_binary(self) -> bool:
        return self.server_exe.exists()

    def is_library_available(self) -> bool:
        if self.has_server_binary():
            return True
        try:
            import llama_cpp  # noqa: F401

            return True
        except Exception:
            return False

    def is_model_installed(self, config: BrainConfig) -> bool:
        path = config.model_path(self.models_dir)
        # Evita tentar carregar arquivo ainda sendo baixado (< 200 MB)
        return path.exists() and path.stat().st_size > 200 * 1024 * 1024

    def is_loaded(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        return self._llm is not None

    def loaded_model_name(self) -> str | None:
        return self._loaded_file if self.is_loaded() else None

    def backend_name(self) -> str | None:
        return self._backend if self.is_loaded() else None

    def unload(self) -> bool:
        with self._lock:
            was_loaded = self.is_loaded()
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=5.0)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
                self._server_port = None
            self._llm = None
            self._loaded_file = None
            self._backend = None
            if was_loaded:
                logger.info("Modelo LLM local descarregado e RAM liberada.")
            return was_loaded

    def maybe_unload_if_idle(self, idle_seconds: int) -> bool:
        if idle_seconds <= 0 or not self.is_loaded():
            return False
        if (time.monotonic() - self._last_used_monotonic) >= idle_seconds:
            return self.unload()
        return False

    def _start_server(self, config: BrainConfig) -> int:
        model_path = config.model_path(self.models_dir)
        port = _find_free_port()
        cmd = [
            str(self.server_exe),
            "-m",
            str(model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-c",
            str(config.n_ctx),
            "-t",
            str(config.n_threads),
            "-b",
            str(config.n_batch),
            "-ub",
            str(config.n_ubatch),
            "-np",
            "1",
            "-ctk",
            config.kv_cache_type,
            "-ctv",
            config.kv_cache_type,
            "-fa",
            "on" if config.flash_attn else "off",
            "--no-warmup",
            "-ngl",
            "0",
        ]
        logger.info(
            "Iniciando llama-server.exe otimizado (CPU, ctx=%d, kv=%s, ub=%d, np=1): %s na porta %d...",
            config.n_ctx,
            config.kv_cache_type,
            config.n_ubatch,
            model_path.name,
            port,
        )
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # Aguarda /health responder ok
        deadline = time.monotonic() + 60.0
        health_url = f"http://127.0.0.1:{port}/health"
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                code = self._proc.returncode
                self._proc = None
                raise RuntimeError(f"llama-server.exe encerrou prematuramente (código {code}).")
            try:
                resp = httpx.get(health_url, timeout=1.0)
                if resp.status_code == 200:
                    self._server_port = port
                    self._loaded_file = config.model_filename
                    self._backend = "llama-server"
                    return port
            except Exception:
                pass
            time.sleep(0.25)

        self.unload()
        raise TimeoutError("Timeout aguardando llama-server.exe carregar o modelo.")

    def _chat_via_server(self, messages: list[dict[str, str]], config: BrainConfig) -> str:
        if self._proc is None or self._proc.poll() is not None or self._loaded_file != config.model_filename:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None
            port = self._start_server(config)
        else:
            port = int(self._server_port or 0)

        url = f"http://127.0.0.1:{port}/v1/chat/completions"
        payload = {
            "messages": messages,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "stream": False,
        }
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        return str(choice.get("message", {}).get("content", "")).strip()

    def _chat_via_python_binding(self, messages: list[dict[str, str]], config: BrainConfig) -> str:
        if self._llm is None or self._loaded_file != config.model_filename:
            from llama_cpp import Llama

            model_path = config.model_path(self.models_dir)
            logger.info("Carregando LLM local via llama-cpp-python: %s", model_path.name)
            self._llm = Llama(
                model_path=str(model_path),
                n_ctx=config.n_ctx,
                n_threads=config.n_threads,
                n_batch=config.n_batch,
                n_gpu_layers=0,
                verbose=False,
            )
            self._loaded_file = config.model_filename
            self._backend = "llama-cpp-python"

        resp = self._llm.create_chat_completion(
            messages=messages,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
        choice = (resp.get("choices") or [{}])[0]
        return str(choice.get("message", {}).get("content", "")).strip()

    def chat(self, messages: list[dict[str, str]], config: BrainConfig) -> str:
        """Executa uma chamada síncrona de chat completion em CPU com lock."""
        model_path = config.model_path(self.models_dir)
        if not model_path.exists():
            raise FileNotFoundError(
                f"Modelo local '{config.model_filename}' não encontrado em {self.models_dir}. "
                "Execute: python scripts/download_llm_model.py"
            )

        with self._lock:
            self._last_used_monotonic = time.monotonic()
            if self.has_server_binary():
                result = self._chat_via_server(messages, config)
            else:
                result = self._chat_via_python_binding(messages, config)
            self._last_used_monotonic = time.monotonic()
            return result
