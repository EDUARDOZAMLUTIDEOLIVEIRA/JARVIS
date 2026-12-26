"""Configuração persistida do sistema de Voz e Áudio do JARVIS (Host)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from host.core.config import PROJECT_ROOT

DEFAULT_VOICE_CONFIG_PATH = PROJECT_ROOT / "host" / "data" / "voice_config.json"
DEFAULT_VOSK_MODEL_DIR = PROJECT_ROOT / "host" / "models" / "vosk" / "vosk-model-small-pt-0.3"
DEFAULT_PIPER_MODELS_DIR = PROJECT_ROOT / "host" / "models" / "piper"
DEFAULT_PIPER_VOICE = "pt_BR-faber-medium"


@dataclass
class VoiceConfig:
    """Preferências configuráveis de entrada/saída, voz e ativação."""

    # Ativação
    wake_word: str = "jarvis"
    auto_start_listening: bool = True
    conversation_timeout_seconds: float = 12.0
    silence_timeout_seconds: float = 1.6
    noise_floor_rms: float = 0.008

    # STT híbrido (Vosk para wake word + faster-whisper para comando em PT-BR)
    use_whisper_for_commands: bool = True
    whisper_model_size: str = "base"

    # Entrada (sempre no Notebook)
    input_device_id: int | None = None

    # Saída configurável: "notebook" ou "pc" (headset do PC Principal)
    output_target: str = "notebook"
    output_device_id: int | None = None
    pc_agent_id: str = "pc-principal"
    pc_output_device_id: int | None = None

    # Síntese de voz (Piper TTS offline)
    voice_name: str = DEFAULT_PIPER_VOICE
    volume: float = 1.0  # 0.0 a 1.5
    speed: float = 1.0   # 0.6 (mais lento) a 1.6 (mais rápido)

    def normalized(self) -> "VoiceConfig":
        target = self.output_target if self.output_target in {"notebook", "pc"} else "notebook"
        vol = max(0.0, min(1.5, float(self.volume)))
        spd = max(0.6, min(1.6, float(self.speed)))
        wake = (self.wake_word or "jarvis").strip().lower()
        return VoiceConfig(
            wake_word=wake,
            auto_start_listening=bool(self.auto_start_listening),
            conversation_timeout_seconds=max(3.0, min(60.0, float(self.conversation_timeout_seconds))),
            silence_timeout_seconds=max(0.6, min(5.0, float(self.silence_timeout_seconds))),
            noise_floor_rms=max(0.001, min(0.2, float(self.noise_floor_rms))),
            use_whisper_for_commands=bool(self.use_whisper_for_commands),
            whisper_model_size=(self.whisper_model_size or "base").strip(),
            input_device_id=self.input_device_id,
            output_target=target,
            output_device_id=self.output_device_id,
            pc_agent_id=(self.pc_agent_id or "pc-principal").strip(),
            pc_output_device_id=self.pc_output_device_id,
            voice_name=(self.voice_name or DEFAULT_PIPER_VOICE).strip(),
            volume=round(vol, 2),
            speed=round(spd, 2),
        )

    def to_dict(self) -> dict:
        return asdict(self)


def load_voice_config(path: Path | None = None) -> VoiceConfig:
    target = path or DEFAULT_VOICE_CONFIG_PATH
    if not target.exists():
        return VoiceConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return VoiceConfig()
        valid_fields = VoiceConfig.__dataclass_fields__.keys()
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return VoiceConfig(**filtered).normalized()
    except Exception:
        return VoiceConfig()


def save_voice_config(config: VoiceConfig, path: Path | None = None) -> VoiceConfig:
    clean = config.normalized()
    target = path or DEFAULT_VOICE_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(clean.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return clean
