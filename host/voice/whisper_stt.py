"""Transcrição de comandos PT-BR de alta precisão via faster-whisper (int8, CPU).

Arquitetura híbrida otimizada para 8 GB RAM (Notebook i5 10ª geração):
- Vosk permanece leve e sempre ativo apenas para detectar a palavra de ativação ("JARVIS").
- Quando o usuário fala o comando, o áudio PCM16 capturado é enviado para o
  faster-whisper (`base`, `int8`, CPU), que entende PT-BR natural, gírias e
  termos em inglês no meio da frase (Spotify, playlist, YouTube, Discord, etc.).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import numpy as np

logger = logging.getLogger("jarvis.host.voice.whisper")

DEFAULT_INITIAL_PROMPT = (
    "JARVIS, abre o Spotify, toca uma música, coloca minha playlist, aumenta o volume, "
    "abaixa o volume, pula a música, pausa, mudo, abre o YouTube, abre o Google, "
    "abre o Discord, pesquisa na internet, como está a memória do PC, desliga o PC, "
    "lembra que, pode autorizar, cancela."
)


def is_faster_whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except Exception:
        return False


class FasterWhisperTranscriber:
    """Wrapper lazy e thread-safe para transcrição PT-BR offline em CPU."""

    def __init__(self, model_size: str = "base", compute_type: str = "int8", cpu_threads: int = 4) -> None:
        self.model_size = model_size
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self._model: Any = None
        self._lock = threading.Lock()

    def is_loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            logger.info(
                "Carregando faster-whisper (%s, %s, threads=%d)...",
                self.model_size,
                self.compute_type,
                self.cpu_threads,
            )
            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
            )
            logger.info("faster-whisper pronto para transcrição PT-BR.")

    def unload(self) -> bool:
        with self._lock:
            was_loaded = self._model is not None
            self._model = None
            if was_loaded:
                logger.info("faster-whisper descarregado da memória RAM.")
            return was_loaded

    def transcribe_pcm16(self, pcm16_bytes: bytes, language: str = "pt") -> str:
        """Transcreve áudio PCM 16-bit mono 16kHz para texto PT-BR."""
        if not pcm16_bytes or len(pcm16_bytes) < 3200:  # < 0.1s
            return ""

        self.load()
        audio_f32 = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0

        with self._lock:
            segments, _info = self._model.transcribe(
                audio_f32,
                language=language,
                initial_prompt=DEFAULT_INITIAL_PROMPT,
                beam_size=1,
                best_of=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip())
        return " ".join(text.split()).strip()
