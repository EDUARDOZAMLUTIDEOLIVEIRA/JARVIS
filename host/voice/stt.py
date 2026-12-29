"""Detecção de palavra de ativação ('JARVIS') e STT offline via Vosk PT-BR."""

from __future__ import annotations

import difflib
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

from host.voice.config import DEFAULT_VOSK_MODEL_DIR

logger = logging.getLogger("jarvis.host.voice.stt")

# Variações fonéticas reais do vosk-model-small-pt-0.3 para "JARVIS"
# (Palavras comuns do dia a dia como "jardim", "jamais", "chaves", "james", "já disse" foram removidas
#  para evitar falsos positivos que acordam o Whisper sem o usuário chamar.)
WAKE_WORD_ALIASES = (
    "jarvis",
    "jarves",
    "jarviz",
    "jarvir",
    "jarvi",
    "jarvs",
    "jarv",
    "javis",
    "javes",
    "javiz",
    "jargis",
    "jardis",
    "garvis",
    "charvis",
    "charves",
    "djarvis",
    "darvis",
    "tarvis",
    "larvis",
    "ja vis",
    "jar vis",
    "jarvix",
    "jarviss",
    "jarbes",
    "jarbs",
    "jerviz",
    "jervis",
    "oi jarvis",
    "ei jarvis",
    "hey jarvis",
)


def clean_stt_transcript(text: str) -> str:
    """Remove gagueiras/palavras consecutivas duplicadas comuns do Vosk/Whisper."""
    words = (text or "").strip().split()
    if not words:
        return ""
    cleaned: list[str] = []
    for w in words:
        if cleaned and _strip_accents(w.lower()) == _strip_accents(cleaned[-1].lower()):
            continue
        cleaned.append(w)
    return " ".join(cleaned)


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def compute_rms_normalized(pcm16_bytes: bytes) -> float:
    """Calcula energia RMS normalizada (0.0 a 1.0) de um bloco PCM 16-bit."""
    if not pcm16_bytes:
        return 0.0
    samples = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(samples * samples)))


def detect_wake_word(text: str, wake_word: str = "jarvis") -> tuple[bool, str]:
    """Detecta a palavra de ativação no texto reconhecido e devolve o comando restante.

    Usa aliases fonéticos do Vosk PT-BR + similaridade fuzzy (ex.: 'jarvs', 'javis', 'já fiz').
    """
    raw_norm = " ".join((text or "").lower().strip().split())
    if not raw_norm:
        return False, ""

    normalized = _strip_accents(raw_norm)
    target = _strip_accents(wake_word.lower().strip())

    candidates = [target]
    if target == "jarvis":
        for alias in WAKE_WORD_ALIASES:
            if alias not in candidates:
                candidates.append(alias)

    # 1. Correspondência exata por palavra/expressão
    for cand in candidates:
        pattern = r"\b" + re.escape(cand) + r"\b"
        match = re.search(pattern, normalized)
        if match:
            remainder = clean_stt_transcript(raw_norm[match.end() :].strip(" ,.!?:;-"))
            return True, remainder

    # 2. Correspondência fuzzy para erros leves do Vosk (ex.: "jerviz", "jarvix")
    if target == "jarvis":
        tokens = list(re.finditer(r"[a-z]+", normalized))
        for tok in tokens:
            word = tok.group(0)
            if 5 <= len(word) <= 8 and word[0] in {"j", "g", "d"}:
                ratio = difflib.SequenceMatcher(None, word, "jarvis").ratio()
                # 0.72 bloqueia falsos positivos comuns como "jardim" (0.67) e "jamais" (0.67)
                if ratio >= 0.72:
                    remainder = clean_stt_transcript(raw_norm[tok.end() :].strip(" ,.!?:;-"))
                    return True, remainder

    return False, raw_norm


class VoskRecognizerWrapper:
    """Carrega o modelo offline Vosk PT-BR sob demanda para escuta em CPU."""

    def __init__(self, model_dir: Path = DEFAULT_VOSK_MODEL_DIR, sample_rate: int = 16000) -> None:
        self.model_dir = model_dir
        self.sample_rate = sample_rate
        self._model: Any = None
        self._recognizer: Any = None

    def is_model_installed(self) -> bool:
        return self.model_dir.exists() and (
            (self.model_dir / "am").exists() or (self.model_dir / "final.mdl").exists()
        )

    def load(self) -> None:
        if self._recognizer is not None:
            return
        if not self.is_model_installed():
            raise FileNotFoundError(
                f"Modelo Vosk PT-BR não encontrado em {self.model_dir}. "
                "Execute: python scripts/download_voice_models.py"
            )
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        logger.info("Carregando modelo Vosk PT-BR: %s", self.model_dir)
        self._model = Model(str(self.model_dir))
        self._recognizer = KaldiRecognizer(self._model, self.sample_rate)
        self._recognizer.SetWords(False)

    def unload(self) -> None:
        self._recognizer = None
        self._model = None

    def reset(self) -> None:
        if self._recognizer is not None:
            self._recognizer.Reset()

    def accept_chunk(self, pcm16_bytes: bytes) -> tuple[bool, str]:
        """Processa um chunk PCM16 mono 16kHz.

        Retorna (is_final, text).
        """
        if self._recognizer is None:
            self.load()
        if self._recognizer.AcceptWaveform(pcm16_bytes):
            data = json.loads(self._recognizer.Result() or "{}")
            return True, str(data.get("text", "")).strip()
        partial = json.loads(self._recognizer.PartialResult() or "{}")
        return False, str(partial.get("partial", "")).strip()

    def final_result(self) -> str:
        if self._recognizer is None:
            return ""
        data = json.loads(self._recognizer.FinalResult() or "{}")
        return str(data.get("text", "")).strip()
