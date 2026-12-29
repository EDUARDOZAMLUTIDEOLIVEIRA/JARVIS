"""Testes automatizados da Etapa 4 — Voz, Wake Word, Configuração e Áudio Remoto."""

from __future__ import annotations

import asyncio
import io
import wave

import httpx
import numpy as np

from host.core.config import HostConfig
from host.voice.devices import apply_wav_volume
from host.voice.remote_audio import send_wav_to_pc
from host.voice.stt import compute_rms_normalized, detect_wake_word
from host.voice.whisper_stt import FasterWhisperTranscriber, is_faster_whisper_available
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def _make_silence_wav(duration_sec: float = 0.25, sample_rate: int = 16000) -> bytes:
    samples = np.full(int(duration_sec * sample_rate), 1000, dtype=np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def test_wake_word_detection():
    assert detect_wake_word("jarvis") == (True, "")
    assert detect_wake_word("ei jarvis aumenta o volume") == (True, "aumenta o volume")
    assert detect_wake_word("oi jarves, que horas sao") == (True, "que horas sao")
    assert detect_wake_word("jarvir quero ouvir uma musica") == (True, "quero ouvir uma musica")
    assert detect_wake_word("jarviz abre o spotify") == (True, "abre o spotify")

    # Falsos positivos comuns reais do host.log NÃO devem disparar wake word
    for fp in ("o seu jardim", "ninguem sabe ninguem jamais", "chaves", "james", "ja disse isso"):
        ok, _ = detect_wake_word(fp)
        assert ok is False, f"Falso positivo detectado para: {fp}"
    assert detect_wake_word("jerviz aumenta o som") == (True, "aumenta o som")
    assert detect_wake_word("javis toca musica") == (True, "toca musica")
    assert detect_wake_word("bom dia tudo bem") == (False, "bom dia tudo bem")


def test_rms_and_wav_volume_scaling():
    silence = np.zeros(1600, dtype=np.int16).tobytes()
    assert compute_rms_normalized(silence) == 0.0

    loud = np.full(1600, 16384, dtype=np.int16).tobytes()
    assert 0.49 < compute_rms_normalized(loud) < 0.51

    wav = _make_silence_wav()
    scaled = apply_wav_volume(wav, volume=0.5)
    with wave.open(io.BytesIO(scaled), "rb") as r:
        data = np.frombuffer(r.readframes(r.getnframes()), dtype=np.int16)
    assert int(data[0]) == 500


async def test_voice_api_and_remote_audio_streaming(tmp_path):
    port = get_free_port()
    token = generate_token()
    host_cfg = HostConfig(
        bind_host="127.0.0.1",
        port=port,
        shared_token=token,
        memory_db_path=str(tmp_path / "voice_test.sqlite3"),
    )
    agent_cfg = AgentConfig(
        host_url=f"ws://127.0.0.1:{port}/ws/agent",
        agent_id="pc-principal",
        shared_token=token,
        connect_timeout_seconds=1.5,
        reconnect_initial_delay=0.1,
    )

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        task = asyncio.create_task(agent.run_forever())
        try:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=8.0) as client:
                # 1. Status e dispositivos
                st = await client.get("/api/voice/status")
                assert st.status_code == 200
                original_cfg = st.json()["config"]
                assert "config" in st.json()

                devs = await client.get("/api/voice/devices")
                assert devs.status_code == 200
                assert devs.json()["pc_online"] is True

                # 2. Atualiza configuração de voz e restaura no final (não polui voice_config.json real!)
                upd = await client.post(
                    "/api/voice/config",
                    json={"output_target": "pc", "volume": 0.9, "speed": 1.1},
                )
                assert upd.status_code == 200
                assert upd.json()["config"]["output_target"] == "pc"
                assert upd.json()["config"]["volume"] == 0.9
                assert upd.json()["config"]["speed"] == 1.1

                await client.post(
                    "/api/voice/config",
                    json={
                        "output_target": original_cfg["output_target"],
                        "volume": original_cfg["volume"],
                        "speed": original_cfg["speed"],
                    },
                )

                # 3. Streaming real de WAV em chunks para o PC Agent (play=False para não emitir som no teste)
                wav = _make_silence_wav(duration_sec=1.2)
                # Testa chunking diretamente via endpoints do protocolo
                start = await client.post(
                    "/api/agents/pc-principal/command",
                    json={
                        "action": "audio.play_start",
                        "params": {"stream_id": "test-stream-1", "total_bytes": len(wav)},
                    },
                )
                assert start.status_code == 200

                import base64

                chunk = await client.post(
                    "/api/agents/pc-principal/command",
                    json={
                        "action": "audio.play_chunk",
                        "params": {
                            "stream_id": "test-stream-1",
                            "data_b64": base64.b64encode(wav).decode("ascii"),
                        },
                    },
                )
                assert chunk.status_code == 200
                assert chunk.json()["data"]["received_bytes"] == len(wav)

                end = await client.post(
                    "/api/agents/pc-principal/command",
                    json={
                        "action": "audio.play_end",
                        "params": {"stream_id": "test-stream-1", "play": False},
                    },
                )
                assert end.status_code == 200
                assert end.json()["data"]["bytes"] == len(wav)
                assert end.json()["data"]["playing"] is False
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)


def test_remote_audio_module_import():
    assert callable(send_wav_to_pc)


def test_whisper_wrapper_interface():
    assert isinstance(is_faster_whisper_available(), bool)
    w = FasterWhisperTranscriber(model_size="base")
    assert w.is_loaded() is False
    assert w.transcribe_pcm16(b"") == ""
    assert w.unload() is False
