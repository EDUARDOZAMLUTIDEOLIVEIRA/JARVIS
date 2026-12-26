"""Fixtures compartilhadas para testes de comunicação em TCP real (loopback)."""

from __future__ import annotations

import os
import socket
import threading
import time
from contextlib import contextmanager
from typing import Iterator

import uvicorn

os.environ.setdefault("JARVIS_DISABLE_VOICE_AUTOSTART", "1")

from host.core.config import HostConfig
from host.network.server import create_app


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_port(host: str, port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"Servidor não subiu em {host}:{port} dentro de {timeout}s.")


@contextmanager
def run_host_server(config: HostConfig) -> Iterator[str]:
    """Inicia um servidor uvicorn real em thread separada e garante shutdown limpo."""
    app = create_app(config)
    uv_config = uvicorn.Config(
        app=app,
        host=config.bind_host,
        port=config.port,
        log_level="error",
        ws_max_size=config.max_message_bytes,
    )
    server = uvicorn.Server(uv_config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        wait_for_port(config.bind_host, config.port)
        yield f"http://{config.bind_host}:{config.port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
