"""Descoberta de dispositivos de áudio, controle de volume PCM e reprodução interrompível."""

from __future__ import annotations

import io
import threading
import wave
from typing import Any

import numpy as np

try:
    import sounddevice as sd
except Exception:  # pragma: no cover
    sd = None

_PLAYBACK_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()


def is_sounddevice_available() -> bool:
    return sd is not None


def list_audio_devices() -> dict[str, Any]:
    """Lista microfones e dispositivos de saída reais disponíveis no Notebook."""
    if sd is None:
        return {"available": False, "inputs": [], "outputs": [], "default_input": None, "default_output": None}

    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    try:
        devices = sd.query_devices()
        default_in, default_out = sd.default.device
        for idx, dev in enumerate(devices):
            name = str(dev.get("name", f"Dispositivo {idx}"))
            if int(dev.get("max_input_channels", 0)) > 0:
                inputs.append({"id": idx, "name": name, "default": idx == default_in})
            if int(dev.get("max_output_channels", 0)) > 0:
                outputs.append({"id": idx, "name": name, "default": idx == default_out})
        return {
            "available": True,
            "inputs": inputs,
            "outputs": outputs,
            "default_input": default_in if isinstance(default_in, int) and default_in >= 0 else None,
            "default_output": default_out if isinstance(default_out, int) and default_out >= 0 else None,
        }
    except Exception as exc:
        return {
            "available": False,
            "error": str(exc),
            "inputs": [],
            "outputs": [],
            "default_input": None,
            "default_output": None,
        }


def apply_wav_volume(wav_bytes: bytes, volume: float = 1.0) -> bytes:
    """Aplica ganho de volume seguro (com clip sem distorção) a um WAV PCM 16-bit."""
    safe_vol = max(0.0, min(1.5, float(volume)))
    if abs(safe_vol - 1.0) < 0.01:
        return wav_bytes

    with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
        params = reader.getparams()
        if params.sampwidth != 2:
            return wav_bytes
        raw = reader.readframes(params.nframes)

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    scaled = np.clip(samples * safe_vol, -32768, 32767).astype(np.int16)

    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as writer:
        writer.setparams(params)
        writer.writeframes(scaled.tobytes())
    return out_buf.getvalue()


def stop_local_playback() -> None:
    """Interrompe imediatamente qualquer fala em reprodução no Notebook."""
    _STOP_EVENT.set()
    if sd is not None:
        try:
            sd.stop()
        except Exception:
            pass


def play_wav_bytes_local(wav_bytes: bytes, device_id: int | None = None, volume: float = 1.0) -> bool:
    """Reproduz WAV no dispositivo selecionado do Notebook. Retorna False se interrompido."""
    if sd is None:
        raise RuntimeError("Biblioteca 'sounddevice' não disponível para reprodução local.")

    adjusted = apply_wav_volume(wav_bytes, volume=volume)
    with wave.open(io.BytesIO(adjusted), "rb") as reader:
        sample_rate = reader.getframerate()
        channels = reader.getnchannels()
        raw = reader.readframes(reader.getnframes())

    audio = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        audio = audio.reshape(-1, channels)

    with _PLAYBACK_LOCK:
        _STOP_EVENT.clear()
        sd.play(audio, samplerate=sample_rate, device=device_id, blocking=False)
        duration = len(audio) / float(max(1, sample_rate))
        interrupted = _STOP_EVENT.wait(timeout=duration + 0.15)
        if interrupted:
            try:
                sd.stop()
            except Exception:
                pass
            return False
        return True
