"""Orquestrador de Voz (Wake word 'JARVIS' + STT offline + TTS offline + saída Notebook/PC)."""

from __future__ import annotations

import asyncio
from collections import deque
import logging
import queue
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

from host.core.state import JarvisStateHub, JarvisStatus
from host.network.agent_registry import AgentRegistry
from host.voice.config import VoiceConfig, load_voice_config, save_voice_config
from host.voice.devices import (
    is_sounddevice_available,
    list_audio_devices,
    play_wav_bytes_local,
    stop_local_playback,
)
from host.voice.remote_audio import send_wav_to_pc, stop_remote_playback
from host.voice.stt import VoskRecognizerWrapper, compute_rms_normalized, detect_wake_word
from host.voice.tts import PiperTTS, list_available_voices
from host.voice.whisper_stt import FasterWhisperTranscriber, is_faster_whisper_available

logger = logging.getLogger("jarvis.host.voice.manager")

CommandCallback = Callable[[str], Awaitable[str | None]]


class VoiceManager:
    """Coordena escuta contínua por wake word, transcrição, resposta falada e interrupção."""

    def __init__(
        self,
        state_hub: JarvisStateHub,
        registry: AgentRegistry,
        on_command: CommandCallback | None = None,
        has_pending_approval: Callable[[], bool] | None = None,
    ) -> None:
        self.state_hub = state_hub
        self.registry = registry
        self.on_command = on_command
        self._has_pending_approval = has_pending_approval
        self.config: VoiceConfig = load_voice_config()
        self.tts = PiperTTS()
        self.stt = VoskRecognizerWrapper()
        self.whisper = FasterWhisperTranscriber(model_size=self.config.whisper_model_size)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._running = False
        self._speaking = False
        self._stop_flag = threading.Event()
        self._listen_thread: threading.Thread | None = None
        self._last_heard = ""
        self._last_spoken = ""
        self._last_error = ""

    def set_command_callback(self, callback: CommandCallback) -> None:
        self.on_command = callback

    def set_pending_approval_check(self, check: Callable[[], bool] | None) -> None:
        self._has_pending_approval = check

    def maybe_unload_whisper_if_idle(self, idle_seconds: int = 180) -> bool:
        return self.whisper.maybe_unload_if_idle(idle_seconds)

    def _is_approval_pending(self) -> bool:
        if self._has_pending_approval is None:
            return False
        try:
            return bool(self._has_pending_approval())
        except Exception:
            return False

    def update_config(self, updates: dict[str, Any]) -> VoiceConfig:
        current = self.config.to_dict()
        for key, value in updates.items():
            if key in current:
                current[key] = value
        self.config = save_voice_config(VoiceConfig(**current))
        return self.config

    def status_dict(self) -> dict[str, Any]:
        return {
            "listening": self._running,
            "speaking": self._speaking,
            "sounddevice_available": is_sounddevice_available(),
            "vosk_installed": self.stt.is_model_installed(),
            "whisper_available": is_faster_whisper_available(),
            "whisper_loaded": self.whisper.is_loaded(),
            "whisper_model_size": self.config.whisper_model_size,
            "piper_installed": self.tts.is_voice_installed(self.config.voice_name),
            "available_voices": list_available_voices(),
            "config": self.config.to_dict(),
            "last_heard": self._last_heard,
            "last_spoken": self._last_spoken,
            "last_error": self._last_error,
        }

    async def get_all_devices(self) -> dict[str, Any]:
        notebook = list_audio_devices()
        pc_outputs: list[dict[str, Any]] = []
        pc_online = self.registry.get_session(self.config.pc_agent_id) is not None
        if pc_online:
            try:
                resp = await self.registry.send_command(self.config.pc_agent_id, "audio.list_outputs", timeout=5.0)
                pc_outputs = resp.get("data", {}).get("outputs", [])
            except Exception as exc:
                logger.warning("Falha ao listar saídas de áudio do PC: %s", exc)
        return {
            "notebook": notebook,
            "pc_online": pc_online,
            "pc_agent_id": self.config.pc_agent_id,
            "pc_outputs": pc_outputs,
        }

    async def start_listening(self) -> dict[str, Any]:
        if self._running:
            return {"ok": True, "already_running": True}
        if not is_sounddevice_available():
            raise RuntimeError("Biblioteca 'sounddevice' não está disponível.")
        if not self.stt.is_model_installed():
            raise FileNotFoundError(
                "Modelo offline Vosk PT-BR não instalado. Execute: python scripts/download_voice_models.py"
            )

        self._loop = asyncio.get_running_loop()
        self._last_error = ""
        self._stop_flag.clear()
        self._running = True
        self._listen_thread = threading.Thread(
            target=self._listen_loop,
            daemon=True,
            name="jarvis-voice-listener",
        )
        self._listen_thread.start()
        await self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()})
        return {"ok": True, "listening": True}

    async def stop_listening(self) -> dict[str, Any]:
        self._stop_flag.set()
        self._running = False
        if self._listen_thread is not None:
            self._listen_thread.join(timeout=2.0)
            self._listen_thread = None
        await self.state_hub.set_status(JarvisStatus.IDLE)
        await self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()})
        return {"ok": True, "listening": False}

    async def stop_speaking(self) -> dict[str, Any]:
        stop_local_playback()
        if self.config.output_target == "pc" and self.registry.get_session(self.config.pc_agent_id) is not None:
            try:
                await stop_remote_playback(self.registry, self.config.pc_agent_id)
            except Exception:
                pass
        self._speaking = False
        await self.state_hub.set_status(JarvisStatus.IDLE)
        await self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()})
        return {"ok": True, "stopped": True}

    async def speak(self, text: str) -> dict[str, Any]:
        """Sintetiza em voz masculina offline (Piper) e reproduz no Notebook ou headset do PC."""
        clean = (text or "").strip()
        if not clean:
            return {"ok": False, "message": "Texto vazio."}

        self._last_spoken = clean
        self._speaking = True
        target = self.config.output_target
        await self.state_hub.set_status(
            JarvisStatus.RESPONDING,
            activity="Respondendo por voz",
            detail=clean[:120],
            source="voice",
        )
        try:
            wav_bytes = await asyncio.to_thread(
                self.tts.synthesize_wav,
                clean,
                self.config.voice_name,
                self.config.speed,
            )
            if target == "pc" and self.registry.get_session(self.config.pc_agent_id) is not None:
                await send_wav_to_pc(
                    registry=self.registry,
                    agent_id=self.config.pc_agent_id,
                    wav_bytes=wav_bytes,
                    device_id=self.config.pc_output_device_id,
                    volume=self.config.volume,
                )
            else:
                await asyncio.to_thread(
                    play_wav_bytes_local,
                    wav_bytes,
                    self.config.output_device_id,
                    self.config.volume,
                )
                target = "notebook"
            return {"ok": True, "target": target, "bytes": len(wav_bytes)}
        finally:
            self._speaking = False
            await self.state_hub.set_status(JarvisStatus.IDLE)
            await self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()})

    def _emit_async(self, coro: Awaitable[Any]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _handle_recognized_command(self, text: str) -> None:
        self._last_heard = text
        logger.info("Comando de voz reconhecido: %s", text)
        self._emit_async(
            self.state_hub.set_status(
                JarvisStatus.THINKING,
                activity="Comando reconhecido",
                detail=f'"{text}"',
                source="voice",
            )
        )
        self._emit_async(self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()}))

        async def _dispatch() -> None:
            if self.on_command is not None:
                reply = await self.on_command(text)
                if reply:
                    await self.speak(reply)
                return
            # Antes da Etapa 5 (Cérebro LLM), confirma reconhecimento localmente
            if self.tts.is_voice_installed(self.config.voice_name):
                await self.speak(f"Às ordens, senhor. Ouvi: {text}. Meu módulo de raciocínio entra na próxima etapa.")
            else:
                await self.state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity="Voz reconhecida",
                    detail=f'"{text}"',
                    source="voice",
                    auto_idle_seconds=3.0,
                )

        self._emit_async(_dispatch())

    def _finalize_command_audio(self, pcm_bytes: bytes, vosk_fallback: str) -> str:
        """Transcreve o comando com faster-whisper (PT-BR preciso) ou cai para o texto do Vosk."""
        final_text = ""
        if self.config.use_whisper_for_commands and is_faster_whisper_available() and len(pcm_bytes) >= 6400:
            try:
                self._emit_async(
                    self.state_hub.set_status(
                        JarvisStatus.THINKING,
                        activity="Transcrevendo com precisão...",
                        detail="Processando áudio em português (Whisper)",
                        source="voice",
                    )
                )
                raw_whisper = self.whisper.transcribe_pcm16(pcm_bytes, language="pt")
                logger.info("Whisper transcreveu: %r (fallback vosk=%r)", raw_whisper, vosk_fallback)
                print(f"[VOZ] Whisper: {raw_whisper!r}")
                if raw_whisper:
                    _, cleaned = detect_wake_word(raw_whisper, wake_word=self.config.wake_word)
                    final_text = cleaned or raw_whisper
            except Exception as exc:
                logger.warning("Falha no faster-whisper, usando fallback Vosk: %s", exc)

        if not final_text:
            _, cleaned_vosk = detect_wake_word(vosk_fallback, wake_word=self.config.wake_word)
            final_text = cleaned_vosk or vosk_fallback
        return " ".join(final_text.split()).strip(" ,.!?:;-")

    def _listen_loop(self) -> None:
        import sounddevice as sd

        audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=40)

        def _callback(indata: bytes, _frames: int, _time_info: Any, _status: Any) -> None:
            try:
                audio_queue.put_nowait(bytes(indata))
            except queue.Full:
                pass

        try:
            self.stt.load()
            awake_until = 0.0
            awaiting_command = False
            last_speech_at = 0.0
            last_meter_sent = 0.0
            last_partial_sent = ""
            command_buffer: list[str] = []
            # Ring buffer dos últimos ~2s para não perder palavras ditas junto com "JARVIS"
            pre_roll: deque[bytes] = deque(maxlen=8)
            command_pcm = bytearray()
            max_command_bytes = 16000 * 2 * 12  # máximo 12s de comando (384 KB RAM)
            command_started_at = 0.0

            def _submit_pending_command() -> None:
                nonlocal awaiting_command
                vosk_text = " ".join(command_buffer).strip()
                pcm_snapshot = bytes(command_pcm)
                command_buffer.clear()
                command_pcm.clear()
                awaiting_command = False
                self.stt.reset()
                if pcm_snapshot or vosk_text:
                    final_cmd = self._finalize_command_audio(pcm_snapshot, vosk_text)
                    if final_cmd:
                        self._handle_recognized_command(final_cmd)
                    else:
                        self._emit_async(self.state_hub.set_status(JarvisStatus.IDLE))

            with sd.RawInputStream(
                samplerate=16000,
                blocksize=4000,
                device=self.config.input_device_id,
                dtype="int16",
                channels=1,
                callback=_callback,
            ):
                logger.info(
                    "Escuta ativa iniciada (wake word='%s', mic=%r, saida=%s, whisper=%s).",
                    self.config.wake_word,
                    self.config.input_device_id,
                    self.config.output_target,
                    self.config.use_whisper_for_commands and is_faster_whisper_available(),
                )
                print(
                    f"[VOZ] Escutando '{self.config.wake_word.upper()}' "
                    f"(mic={self.config.input_device_id or 'padrao'}, saida={self.config.output_target}, "
                    f"whisper={'ativo' if (self.config.use_whisper_for_commands and is_faster_whisper_available()) else 'off'})"
                )
                while not self._stop_flag.is_set():
                    try:
                        chunk = audio_queue.get(timeout=0.25)
                    except queue.Empty:
                        if awaiting_command and command_pcm and (time.monotonic() - last_speech_at) > self.config.silence_timeout_seconds:
                            _submit_pending_command()
                        continue

                    # Enquanto o JARVIS fala, ignora eco leve no modo passivo
                    if self._speaking:
                        pre_roll.clear()
                        continue

                    rms = compute_rms_normalized(chunk)
                    now = time.monotonic()
                    if rms >= self.config.noise_floor_rms:
                        last_speech_at = now

                    if awaiting_command:
                        if len(command_pcm) < max_command_bytes:
                            command_pcm.extend(chunk)
                    else:
                        pre_roll.append(chunk)

                    is_final, text = self.stt.accept_chunk(chunk)

                    # Telemetria leve de microfone para a UI (máx ~8 Hz, só se houver janela aberta)
                    # Só mostra a legenda "Ouvindo: ..." após a palavra de ativação!
                    if (
                        self.state_hub.client_count() > 0
                        and ((now - last_meter_sent) >= 0.12 or (awaiting_command and text and text != last_partial_sent))
                    ):
                        last_meter_sent = now
                        last_partial_sent = text
                        level = min(1.0, rms * 14.0)
                        self._emit_async(
                            self.state_hub.broadcast(
                                {
                                    "type": "mic",
                                    "level": round(level, 3),
                                    "rms": round(rms, 4),
                                    "hearing": text[:80] if awaiting_command else "",
                                    "awaiting": awaiting_command,
                                    "listening": True,
                                }
                            )
                        )

                    if is_final and text:
                        logger.info("Vosk ouviu (final): %r | awaiting=%s", text, awaiting_command)
                        print(f"[VOZ] Ouviu: {text!r} (escutando_comando={awaiting_command})")

                    # Timeout de silêncio ou duração máxima enquanto grava o comando
                    if awaiting_command:
                        silence_elapsed = now - last_speech_at
                        total_elapsed = now - command_started_at
                        if (command_buffer or is_final) and silence_elapsed > self.config.silence_timeout_seconds:
                            if is_final and text:
                                command_buffer.append(text)
                            _submit_pending_command()
                            continue
                        if total_elapsed > 11.5:
                            if text:
                                command_buffer.append(text)
                            _submit_pending_command()
                            continue

                    # Se há autorização pendente e o usuário começou a falar (RMS acima do ruído),
                    # entra direto em captura mesmo antes do Vosk emitir texto parcial!
                    if not awaiting_command and self._is_approval_pending() and rms >= self.config.noise_floor_rms:
                        awaiting_command = True
                        command_started_at = now
                        awake_until = now + max(15.0, self.config.conversation_timeout_seconds)
                        last_speech_at = now
                        command_pcm.clear()
                        for buf_chunk in list(pre_roll)[-4:]:
                            command_pcm.extend(buf_chunk)
                        command_pcm.extend(chunk)
                        if is_final and text:
                            command_buffer = [text]
                        pre_roll.clear()
                        self._emit_async(
                            self.state_hub.set_status(
                                JarvisStatus.LISTENING,
                                activity="Aguardando autorização por voz...",
                                detail=text or "Diga 'sim, eu autorizo' ou 'cancela'.",
                                source="voice",
                            )
                        )
                        continue

                    if not text:
                        if awaiting_command and now > awake_until and not command_buffer:
                            awaiting_command = False
                            command_pcm.clear()
                            self._emit_async(self.state_hub.set_status(JarvisStatus.IDLE))
                        continue

                    if not awaiting_command:
                        # Se há autorização pendente (ex.: envio de WhatsApp), aceita resposta direta sem exigir wake word!
                        if self._is_approval_pending():
                            if rms >= self.config.noise_floor_rms or text:
                                awaiting_command = True
                                command_started_at = now
                                awake_until = now + max(15.0, self.config.conversation_timeout_seconds)
                                last_speech_at = now
                                command_pcm.clear()
                                for buf_chunk in list(pre_roll)[-6:]:
                                    command_pcm.extend(buf_chunk)
                                if is_final and text:
                                    command_buffer = [text]
                                pre_roll.clear()
                                self._emit_async(
                                    self.state_hub.set_status(
                                        JarvisStatus.LISTENING,
                                        activity="Aguardando autorização por voz...",
                                        detail=text or "Diga 'autorizo' ou 'cancela'.",
                                        source="voice",
                                    )
                                )
                            continue

                        detected, remainder = detect_wake_word(text, wake_word=self.config.wake_word)
                        if detected:
                            logger.info("Palavra de ativação '%s' detectada em %r -> resto=%r", self.config.wake_word, text, remainder)
                            print(f"[VOZ] >>> ATIVADO por '{self.config.wake_word.upper()}'! Comando: {remainder!r}")
                            if is_final and remainder:
                                # Frase completa em um único fôlego: usa pre_roll + chunk atual no Whisper!
                                combined_pcm = b"".join(pre_roll)
                                pre_roll.clear()
                                self.stt.reset()
                                final_cmd = self._finalize_command_audio(combined_pcm, remainder)
                                if final_cmd:
                                    self._handle_recognized_command(final_cmd)
                                awake_until = now + self.config.conversation_timeout_seconds
                            else:
                                awaiting_command = True
                                command_started_at = now
                                awake_until = now + self.config.conversation_timeout_seconds
                                last_speech_at = now
                                command_pcm.clear()
                                # Sempre inclui o final do pre_roll (~1.5s) para não cortar a primeira palavra ("abre", "toca", etc.)
                                for buf_chunk in list(pre_roll)[-6:]:
                                    command_pcm.extend(buf_chunk)
                                if remainder:
                                    command_buffer = [remainder]
                                pre_roll.clear()
                                self._emit_async(
                                    self.state_hub.set_status(
                                        JarvisStatus.LISTENING,
                                        activity="Escutando você...",
                                        detail=remainder or "Pode falar o comando.",
                                        source="voice",
                                    )
                                )
                        continue

                    # Já está escutando o comando
                    _, cleaned_partial = detect_wake_word(text, wake_word=self.config.wake_word)
                    display_text = cleaned_partial or text
                    self._emit_async(
                        self.state_hub.set_status(
                            JarvisStatus.LISTENING,
                            activity="Escutando...",
                            detail=display_text,
                            source="voice",
                        )
                    )
                    if is_final:
                        _, cleaned = detect_wake_word(text, wake_word=self.config.wake_word)
                        if cleaned:
                            command_buffer.append(cleaned)
                        # Se já houver comando claro e breve pausa, finaliza via Whisper
                        if command_buffer and (now - last_speech_at) >= min(0.8, self.config.silence_timeout_seconds):
                            _submit_pending_command()
                            awake_until = now + self.config.conversation_timeout_seconds
        except Exception as exc:
            self._last_error = str(exc)
            logger.exception("Erro no loop de escuta de voz: %s", exc)
        finally:
            self._running = False
            self._emit_async(self.state_hub.set_status(JarvisStatus.IDLE))
            self._emit_async(self.state_hub.broadcast({"type": "voice", "voice": self.status_dict()}))
