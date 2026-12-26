"""Envio de áudio WAV sintetizado no Notebook para reprodução no headset do PC Principal.

Respeita o limite de 64 KB do protocolo v1 dividindo o áudio em chunks base64 seguros.
Zero IA e zero processamento de voz no PC Principal.
"""

from __future__ import annotations

import base64
import uuid
from typing import Any

from host.network.agent_registry import AgentRegistry
from host.voice.devices import apply_wav_volume

# 28 KB binários -> ~38 KB em base64 (muito abaixo do limite de 64 KB do envelope JSON)
RAW_CHUNK_BYTES = 28 * 1024


async def send_wav_to_pc(
    registry: AgentRegistry,
    agent_id: str,
    wav_bytes: bytes,
    device_id: int | None = None,
    volume: float = 1.0,
) -> dict[str, Any]:
    """Transmite o WAV em chunks pelo WebSocket autenticado e inicia reprodução no PC."""
    adjusted = apply_wav_volume(wav_bytes, volume=volume)
    stream_id = uuid.uuid4().hex[:12]

    await registry.send_command(
        agent_id=agent_id,
        action="audio.play_start",
        params={"stream_id": stream_id, "device_id": device_id, "total_bytes": len(adjusted)},
        timeout=6.0,
    )

    seq = 0
    for offset in range(0, len(adjusted), RAW_CHUNK_BYTES):
        chunk = adjusted[offset : offset + RAW_CHUNK_BYTES]
        b64 = base64.b64encode(chunk).decode("ascii")
        await registry.send_command(
            agent_id=agent_id,
            action="audio.play_chunk",
            params={"stream_id": stream_id, "seq": seq, "data_b64": b64},
            timeout=6.0,
        )
        seq += 1

    return await registry.send_command(
        agent_id=agent_id,
        action="audio.play_end",
        params={"stream_id": stream_id, "play": True},
        timeout=30.0,
    )


async def stop_remote_playback(registry: AgentRegistry, agent_id: str) -> dict[str, Any]:
    return await registry.send_command(
        agent_id=agent_id,
        action="audio.stop",
        params={},
        timeout=5.0,
    )
