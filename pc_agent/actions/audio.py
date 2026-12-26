"""Reprodução remota leve de áudio WAV no PC Principal (ZERO IA, ZERO GPU)."""

from __future__ import annotations

import base64
import binascii
import io
import logging
import platform
import threading
import time
import wave
from typing import Any

from pc_agent.actions.apps import AppControlError
from shared.protocol import ErrorCode

logger = logging.getLogger("jarvis.agent.audio")

try:
    import sounddevice as sd
except Exception:  # pragma: no cover
    sd = None

if platform.system() == "Windows":
    import winsound
else:  # pragma: no cover
    winsound = None

_STREAMS: dict[str, bytearray] = {}
_STREAM_DEVICES: dict[str, int | None] = {}
_STREAM_CREATED_AT: dict[str, float] = {}
_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()
_MAX_STREAM_BYTES = 12 * 1024 * 1024  # limite de segurança: 12 MB
_STREAM_TTL_SECONDS = 120.0


def _purge_stale_streams_locked() -> None:
    now = time.monotonic()
    for sid, created in list(_STREAM_CREATED_AT.items()):
        if (now - created) > _STREAM_TTL_SECONDS:
            _STREAM_CREATED_AT.pop(sid, None)
            _STREAMS.pop(sid, None)
            _STREAM_DEVICES.pop(sid, None)


def list_output_devices() -> dict[str, Any]:
    if sd is None:
        return {
            "available": winsound is not None,
            "backend": "winsound" if winsound is not None else "none",
            "outputs": [{"id": None, "name": "Dispositivo padrão do Windows", "default": True}] if winsound else [],
        }

    outputs: list[dict[str, Any]] = []
    try:
        default_out = sd.default.device[1]
        for idx, dev in enumerate(sd.query_devices()):
            if int(dev.get("max_output_channels", 0)) > 0:
                outputs.append({"id": idx, "name": str(dev.get("name", f"Saída {idx}")), "default": idx == default_out})
        return {"available": True, "backend": "sounddevice", "outputs": outputs}
    except Exception as exc:
        return {"available": False, "backend": "error", "error": str(exc), "outputs": []}


def audio_play_start(stream_id: str, device_id: int | None = None, total_bytes: int = 0) -> dict[str, Any]:
    sid = (stream_id or "").strip()
    if not sid:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "Parâmetro 'stream_id' é obrigatório.")
    if total_bytes > _MAX_STREAM_BYTES:
        raise AppControlError(ErrorCode.MESSAGE_TOO_LARGE, "Áudio excede o limite de segurança de 12 MB.")
    with _LOCK:
        _purge_stale_streams_locked()
        _STREAMS[sid] = bytearray()
        _STREAM_DEVICES[sid] = device_id
        _STREAM_CREATED_AT[sid] = time.monotonic()
    return {"ok": True, "stream_id": sid, "accepted": True}


def audio_play_chunk(stream_id: str, data_b64: str) -> dict[str, Any]:
    sid = (stream_id or "").strip()
    try:
        raw = base64.b64decode(data_b64.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise AppControlError(ErrorCode.INVALID_PARAMS, f"Chunk base64 inválido: {exc}") from exc

    with _LOCK:
        _purge_stale_streams_locked()
        buf = _STREAMS.get(sid)
        if buf is None:
            raise AppControlError(ErrorCode.INVALID_PARAMS, f"Stream de áudio desconhecido ou expirado: '{sid}'.")
        if len(buf) + len(raw) > _MAX_STREAM_BYTES:
            _STREAMS.pop(sid, None)
            _STREAM_DEVICES.pop(sid, None)
            _STREAM_CREATED_AT.pop(sid, None)
            raise AppControlError(ErrorCode.MESSAGE_TOO_LARGE, "Áudio acumulado excedeu 12 MB.")
        buf.extend(raw)
        _STREAM_CREATED_AT[sid] = time.monotonic()
        size = len(buf)
    return {"ok": True, "stream_id": sid, "received_bytes": size}


def audio_stop() -> dict[str, Any]:
    _STOP_EVENT.set()
    if sd is not None:
        try:
            sd.stop()
        except Exception:
            pass
    if winsound is not None:
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
    return {"ok": True, "stopped": True}


def _play_wav_sync(wav_bytes: bytes, device_id: int | None) -> None:
    _STOP_EVENT.clear()
    try:
        if sd is not None:
            import numpy as np

            with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
                sr = reader.getframerate()
                ch = reader.getnchannels()
                raw = reader.readframes(reader.getnframes())
            data = np.frombuffer(raw, dtype=np.int16)
            if ch > 1:
                data = data.reshape(-1, ch)
            sd.play(data, samplerate=sr, device=device_id, blocking=False)
            duration = len(data) / float(max(1, sr))
            if _STOP_EVENT.wait(timeout=duration + 0.15):
                try:
                    sd.stop()
                except Exception:
                    pass
            return

        if winsound is not None:
            winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
            return

        logger.warning("Nenhum backend de áudio disponível no PC Principal.")
    except Exception as exc:
        logger.warning("Falha ao reproduzir áudio remoto no dispositivo %r: %s", device_id, exc)


def audio_play_end(stream_id: str, play: bool = True) -> dict[str, Any]:
    sid = (stream_id or "").strip()
    with _LOCK:
        buf = _STREAMS.pop(sid, None)
        dev_id = _STREAM_DEVICES.pop(sid, None)
        _STREAM_CREATED_AT.pop(sid, None)
    if buf is None:
        raise AppControlError(ErrorCode.INVALID_PARAMS, f"Stream de áudio não encontrado: '{sid}'.")

    wav_bytes = bytes(buf)
    if play:
        threading.Thread(target=_play_wav_sync, args=(wav_bytes, dev_id), daemon=True).start()
    return {"ok": True, "stream_id": sid, "bytes": len(wav_bytes), "playing": bool(play)}
