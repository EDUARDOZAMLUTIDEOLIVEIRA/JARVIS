"""Síntese de voz neural offline PT-BR via Piper TTS (carregamento sob demanda)."""

from __future__ import annotations

import io
import inspect
import logging
import wave
from pathlib import Path
from typing import Any

from host.voice.config import DEFAULT_PIPER_MODELS_DIR, DEFAULT_PIPER_VOICE

logger = logging.getLogger("jarvis.host.voice.tts")


def list_available_voices(models_dir: Path = DEFAULT_PIPER_MODELS_DIR) -> list[dict[str, Any]]:
    """Lista modelos de voz Piper (.onnx) instalados localmente."""
    if not models_dir.exists():
        return []
    voices: list[dict[str, Any]] = []
    for onnx_path in sorted(models_dir.glob("*.onnx")):
        config_path = onnx_path.with_suffix(".onnx.json")
        voices.append(
            {
                "name": onnx_path.stem,
                "path": str(onnx_path),
                "has_config": config_path.exists(),
                "size_mb": round(onnx_path.stat().st_size / (1024 * 1024), 1),
            }
        )
    return voices


class PiperTTS:
    """Wrapper leve para Piper TTS com cache do modelo ativo e ajuste de velocidade."""

    def __init__(self, models_dir: Path = DEFAULT_PIPER_MODELS_DIR) -> None:
        self.models_dir = models_dir
        self._loaded_name: str | None = None
        self._voice: Any = None

    def model_path(self, voice_name: str = DEFAULT_PIPER_VOICE) -> Path:
        return self.models_dir / f"{voice_name}.onnx"

    def is_voice_installed(self, voice_name: str = DEFAULT_PIPER_VOICE) -> bool:
        p = self.model_path(voice_name)
        return p.exists() and p.with_suffix(".onnx.json").exists()

    def unload(self) -> None:
        """Libera memória RAM do modelo TTS quando não estiver em uso."""
        self._voice = None
        self._loaded_name = None

    def _ensure_loaded(self, voice_name: str) -> Any:
        if self._voice is not None and self._loaded_name == voice_name:
            return self._voice

        if not self.is_voice_installed(voice_name):
            raise FileNotFoundError(
                f"Modelo de voz Piper '{voice_name}' não encontrado em {self.models_dir}. "
                "Execute: python scripts/download_voice_models.py"
            )

        from piper import PiperVoice

        onnx_file = self.model_path(voice_name)
        logger.info("Carregando voz Piper offline: %s", onnx_file.name)
        self._voice = PiperVoice.load(str(onnx_file))
        self._loaded_name = voice_name
        return self._voice

    def synthesize_wav(
        self,
        text: str,
        voice_name: str = DEFAULT_PIPER_VOICE,
        speed: float = 1.0,
    ) -> bytes:
        """Sintetiza texto em português para bytes WAV PCM 16-bit."""
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Texto vazio para síntese de voz.")

        voice = self._ensure_loaded(voice_name)
        # No Piper, length_scale < 1 acelera e > 1 desacelera
        length_scale = round(1.0 / max(0.6, min(1.6, float(speed))), 3)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav_file:
            # Suporta piper-tts 1.x (synthesize_wav + SynthesisConfig) e versões legadas
            if hasattr(voice, "synthesize_wav"):
                sig = inspect.signature(voice.synthesize_wav)
                if "syn_config" in sig.parameters:
                    try:
                        from piper.config import SynthesisConfig

                        syn_cfg = SynthesisConfig(length_scale=length_scale)
                        voice.synthesize_wav(clean_text, wav_file, syn_config=syn_cfg)
                    except Exception:
                        voice.synthesize_wav(clean_text, wav_file)
                else:
                    voice.synthesize_wav(clean_text, wav_file, length_scale=length_scale)
            else:
                voice.synthesize(clean_text, wav_file, length_scale=length_scale)
        return buf.getvalue()
