"""Gerenciador de estado visual em tempo real do JARVIS (push para a interface via WebSocket)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from shared.protocol import utc_now_iso

logger = logging.getLogger("jarvis.host.state")

UISendFunc = Callable[[dict[str, Any]], Awaitable[None]]


class JarvisStatus(str, Enum):
    """Estados visuais suportados pela interface futurista J.A.R.V.I.S."""

    IDLE = "idle"              # Aguardando (apenas orbe azul + J.A.R.V.I.S.)
    LISTENING = "listening"    # Escutando comando de voz
    THINKING = "thinking"      # Pensando / raciocinando
    SEARCHING = "searching"    # Pesquisando na internet
    EXECUTING = "executing"    # Executando tarefa / comando no PC
    RESPONDING = "responding"  # Respondendo ao usuário
    OFFLINE = "offline"        # Desconectado


@dataclass
class JarvisUIState:
    """Estado instantâneo exibido no HUD do Host."""

    status: JarvisStatus = JarvisStatus.IDLE
    activity: str = ""
    detail: str = ""
    source: str = ""
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "activity": self.activity,
            "detail": self.detail,
            "source": self.source,
            "updated_at": self.updated_at,
        }


class JarvisStateHub:
    """Mantém o estado atual e distribui atualizações em tempo real para todas as janelas UI."""

    def __init__(self) -> None:
        self.state = JarvisUIState()
        self._clients: set[Any] = set()
        self._lock = asyncio.Lock()
        self._idle_reset_task: asyncio.Task[None] | None = None

    async def register_client(self, ws: Any) -> None:
        async with self._lock:
            self._clients.add(ws)

    async def unregister_client(self, ws: Any) -> None:
        async with self._lock:
            self._clients.discard(ws)

    def client_count(self) -> int:
        return len(self._clients)

    async def set_status(
        self,
        status: JarvisStatus,
        activity: str = "",
        detail: str = "",
        source: str = "",
        auto_idle_seconds: float | None = None,
    ) -> None:
        """Atualiza o estado e notifica imediatamente todas as interfaces abertas."""
        if self._idle_reset_task is not None and not self._idle_reset_task.done():
            self._idle_reset_task.cancel()
            self._idle_reset_task = None

        self.state = JarvisUIState(
            status=status,
            activity=activity,
            detail=detail,
            source=source,
            updated_at=utc_now_iso(),
        )
        await self.broadcast({"type": "state", "state": self.state.to_dict()})

        if auto_idle_seconds is not None and auto_idle_seconds > 0 and status != JarvisStatus.IDLE:
            self._idle_reset_task = asyncio.create_task(self._reset_to_idle_after(auto_idle_seconds))

    async def _reset_to_idle_after(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            self.state = JarvisUIState(status=JarvisStatus.IDLE, updated_at=utc_now_iso())
            await self.broadcast({"type": "state", "state": self.state.to_dict()})
        except asyncio.CancelledError:
            pass

    async def broadcast(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._clients)
        if not clients:
            return

        stale: list[Any] = []
        for ws in clients:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)

        if stale:
            async with self._lock:
                for ws in stale:
                    self._clients.discard(ws)

    async def close_all(self) -> None:
        if self._idle_reset_task is not None and not self._idle_reset_task.done():
            self._idle_reset_task.cancel()
        async with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for ws in clients:
            try:
                await ws.close()
            except Exception:
                pass
