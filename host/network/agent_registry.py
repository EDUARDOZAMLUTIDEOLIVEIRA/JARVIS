"""Gerenciamento de sessões WebSocket autenticadas, heartbeat e RPC bidirecional."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from shared import (
    ErrorCode,
    MessageType,
    WSCloseCode,
    build_message,
    encode_message,
    utc_now_iso,
)

logger = logging.getLogger("jarvis.host.registry")


class AgentOfflineError(RuntimeError):
    """Lançado quando o agente solicitado não está conectado."""


class AgentCommandError(RuntimeError):
    """Lançado quando o agente retorna falha ao executar um comando."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class AgentSession:
    """Representa uma conexão WebSocket autenticada com um agente remoto."""

    agent_id: str
    websocket: WebSocket
    remote_ip: str
    connected_at: str = field(default_factory=utc_now_iso)
    connected_monotonic: float = field(default_factory=time.monotonic)
    last_seen_at: str = field(default_factory=utc_now_iso)
    last_pong_monotonic: float = field(default_factory=time.monotonic)
    last_rtt_ms: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    _pending: dict[str, asyncio.Future[dict[str, Any]]] = field(default_factory=dict, init=False, repr=False)
    _ping_sent_at: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _send_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)

    async def send_json_message(self, message: dict[str, Any], max_bytes: int) -> None:
        """Envia uma mensagem serializada com lock (thread-safe entre corrotinas)."""
        raw = encode_message(message, max_bytes=max_bytes)
        async with self._send_lock:
            if self._closed:
                raise AgentOfflineError(f"Sessão do agente '{self.agent_id}' já foi encerrada.")
            await self.websocket.send_text(raw)

    def mark_activity(self) -> None:
        self.last_seen_at = utc_now_iso()
        self.last_pong_monotonic = time.monotonic()

    def register_pending(self, msg_id: str) -> asyncio.Future[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[msg_id] = fut
        return fut

    def resolve_pending(self, msg_id: str, message: dict[str, Any]) -> bool:
        fut = self._pending.pop(msg_id, None)
        if fut is not None and not fut.done():
            fut.set_result(message)
            return True
        return False

    def cancel_pending(self, msg_id: str) -> None:
        fut = self._pending.pop(msg_id, None)
        if fut is not None and not fut.done():
            fut.cancel()

    def mark_ping_sent(self, msg_id: str) -> None:
        self._ping_sent_at[msg_id] = time.monotonic()

    def record_pong(self, msg_id: str) -> float | None:
        self.mark_activity()
        sent_at = self._ping_sent_at.pop(msg_id, None)
        if sent_at is not None:
            rtt = (time.monotonic() - sent_at) * 1000.0
            self.last_rtt_ms = round(rtt, 2)
            return self.last_rtt_ms
        return None

    async def close(self, code: int = WSCloseCode.NORMAL_SHUTDOWN, reason: str = "") -> None:
        if self._closed:
            return
        self._closed = True
        for msg_id, fut in list(self._pending.items()):
            if not fut.done():
                fut.set_exception(AgentOfflineError(f"Agente '{self.agent_id}' desconectado."))
            self._pending.pop(msg_id, None)
        self._ping_sent_at.clear()
        try:
            await self.websocket.close(code=code, reason=reason)
        except Exception:
            pass

    def to_status_dict(self) -> dict[str, Any]:
        uptime = round(time.monotonic() - self.connected_monotonic, 2)
        return {
            "agent_id": self.agent_id,
            "connected": not self._closed,
            "remote_ip": self.remote_ip,
            "connected_at": self.connected_at,
            "last_seen_at": self.last_seen_at,
            "uptime_seconds": uptime,
            "last_rtt_ms": self.last_rtt_ms,
            "metadata": self.metadata,
        }


class AgentRegistry:
    """Registro central de agentes conectados ao Host JARVIS."""

    def __init__(
        self,
        heartbeat_interval_seconds: float = 15.0,
        heartbeat_timeout_seconds: float = 10.0,
        max_message_bytes: int = 65_536,
        history_size: int = 200,
        on_change: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self.max_message_bytes = max_message_bytes
        self._sessions: dict[str, AgentSession] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=history_size)
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._on_change = on_change

    def set_change_listener(self, callback: Callable[[dict[str, Any]], Awaitable[None]] | None) -> None:
        self._on_change = callback

    def _emit_change(self, event: dict[str, Any]) -> None:
        if self._on_change is None:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._on_change(event))
        except RuntimeError:
            pass

    def record_event(self, event_type: str, agent_id: str | None = None, details: dict[str, Any] | None = None) -> None:
        event = {
            "timestamp": utc_now_iso(),
            "type": event_type,
            "agent_id": agent_id,
            "details": details or {},
        }
        self._events.append(event)
        self._emit_change({"type": "event", "event": event, "agents": self.list_agents()})

    async def start(self) -> None:
        self._stopping = False
        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(), name="jarvis-host-heartbeat")

    async def stop(self) -> None:
        self._stopping = True
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass
            self._heartbeat_task = None

        for session in list(self._sessions.values()):
            await session.close(code=WSCloseCode.NORMAL_SHUTDOWN, reason="Host shutting down")
        self._sessions.clear()

    async def register(self, session: AgentSession) -> None:
        previous = self._sessions.get(session.agent_id)
        self._sessions[session.agent_id] = session
        if previous is not None and previous is not session:
            logger.warning(
                "Sessão anterior do agente '%s' (%s) substituída por nova conexão (%s).",
                session.agent_id,
                previous.remote_ip,
                session.remote_ip,
            )
            self.record_event("agent.replaced", session.agent_id, {"old_ip": previous.remote_ip, "new_ip": session.remote_ip})
            await previous.close(
                code=WSCloseCode.REPLACED_BY_NEW_SESSION,
                reason="Replaced by newer authenticated session",
            )
        logger.info("Agente '%s' conectado de %s.", session.agent_id, session.remote_ip)
        self.record_event("agent.connected", session.agent_id, {"remote_ip": session.remote_ip})

    async def unregister(self, session: AgentSession, reason: str = "disconnected") -> None:
        # Só remove se ainda for a sessão ativa (protege reconexões rápidas)
        if self._sessions.get(session.agent_id) is session:
            del self._sessions[session.agent_id]
            logger.info("Agente '%s' desconectado (%s).", session.agent_id, reason)
            self.record_event("agent.disconnected", session.agent_id, {"reason": reason})
        await session.close(code=WSCloseCode.NORMAL_SHUTDOWN, reason=reason)

    def get_session(self, agent_id: str) -> AgentSession | None:
        return self._sessions.get(agent_id)

    def list_agents(self) -> list[dict[str, Any]]:
        return [session.to_status_dict() for session in self._sessions.values()]

    def recent_events(self, limit: int = 25) -> list[dict[str, Any]]:
        items = list(self._events)
        return items[-max(1, min(limit, 200)) :]

    async def send_command(
        self,
        agent_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Envia um comando RPC ao agente autenticado e aguarda o resultado."""
        session = self._sessions.get(agent_id)
        if session is None:
            raise AgentOfflineError(f"Agente '{agent_id}' está desconectado.")

        msg = build_message(
            MessageType.COMMAND,
            payload={"action": action, "params": params or {}},
        )
        msg_id = msg["id"]
        fut = session.register_pending(msg_id)
        started = time.monotonic()

        try:
            await session.send_json_message(msg, max_bytes=self.max_message_bytes)
            response = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            session.cancel_pending(msg_id)
            self.record_event("command.timeout", agent_id, {"action": action, "msg_id": msg_id})
            raise TimeoutError(f"Timeout aguardando resposta de '{agent_id}' para '{action}'.") from exc
        except AgentOfflineError:
            session.cancel_pending(msg_id)
            raise
        except Exception:
            session.cancel_pending(msg_id)
            raise

        roundtrip_ms = round((time.monotonic() - started) * 1000.0, 2)
        msg_type = response.get("type")
        payload = response.get("payload", {})

        if msg_type == MessageType.ERROR.value or not payload.get("ok", True):
            err_code = str(payload.get("code", ErrorCode.EXECUTION_ERROR.value))
            err_msg = str(payload.get("message", "Erro ao executar comando no agente."))
            self.record_event("command.error", agent_id, {"action": action, "code": err_code, "rtt_ms": roundtrip_ms})
            raise AgentCommandError(err_code, err_msg)

        self.record_event("command.ok", agent_id, {"action": action, "rtt_ms": roundtrip_ms})
        return {
            "id": msg_id,
            "agent_id": agent_id,
            "action": action,
            "ok": True,
            "roundtrip_ms": roundtrip_ms,
            "data": payload.get("data", {}),
        }

    async def send_ping(self, agent_id: str, timeout: float = 5.0) -> dict[str, Any]:
        """Envia ping de aplicação e mede latência real (RTT em ms)."""
        session = self._sessions.get(agent_id)
        if session is None:
            raise AgentOfflineError(f"Agente '{agent_id}' está desconectado.")

        msg = build_message(MessageType.PING, payload={"seq_time": time.monotonic()})
        msg_id = msg["id"]
        fut = session.register_pending(msg_id)
        session.mark_ping_sent(msg_id)
        started = time.monotonic()

        try:
            await session.send_json_message(msg, max_bytes=self.max_message_bytes)
            response = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            session.cancel_pending(msg_id)
            raise TimeoutError(f"Timeout de ping para '{agent_id}'.") from exc

        rtt_ms = round((time.monotonic() - started) * 1000.0, 2)
        session.last_rtt_ms = rtt_ms
        self.record_event("ping.ok", agent_id, {"rtt_ms": rtt_ms})
        return {
            "agent_id": agent_id,
            "ok": True,
            "rtt_ms": rtt_ms,
            "agent_timestamp": response.get("timestamp"),
        }

    async def _heartbeat_loop(self) -> None:
        """Verifica saúde de todas as sessões ativas periodicamente."""
        while not self._stopping:
            await asyncio.sleep(self.heartbeat_interval_seconds)
            now = time.monotonic()
            max_silence = self.heartbeat_interval_seconds + self.heartbeat_timeout_seconds

            for session in list(self._sessions.values()):
                silence = now - session.last_pong_monotonic
                if silence > max_silence:
                    logger.warning(
                        "Agente '%s' sem resposta há %.1fs (limite: %.1fs). Encerrando sessão.",
                        session.agent_id,
                        silence,
                        max_silence,
                    )
                    await self.unregister(session, reason="heartbeat_timeout")
                    continue

                ping_msg = build_message(MessageType.PING, payload={"source": "heartbeat"})
                session.mark_ping_sent(ping_msg["id"])
                try:
                    await session.send_json_message(ping_msg, max_bytes=self.max_message_bytes)
                except Exception as exc:
                    logger.warning("Falha ao enviar heartbeat para '%s': %s", session.agent_id, exc)
                    await self.unregister(session, reason="heartbeat_send_failed")
