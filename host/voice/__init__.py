"""Módulo de Voz e Áudio offline (Etapa 4: Vosk + Piper + saída remota no PC)."""

from host.voice.config import VoiceConfig, load_voice_config, save_voice_config
from host.voice.manager import VoiceManager
from host.voice.stt import detect_wake_word
from host.voice.tts import PiperTTS, list_available_voices

__all__ = [
    "VoiceConfig",
    "VoiceManager",
    "PiperTTS",
    "detect_wake_word",
    "list_available_voices",
    "load_voice_config",
    "save_voice_config",
]
