"""Fila de aprovação humana em tempo real para ações críticas/sensíveis."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from shared.protocol import utc_now_iso


@dataclass
class ApprovalRequest:
    """Solicitação pendente aguardando autorização explícita do usuário."""

    id: str
    agent_id: str
    action: str
    params: dict[str, Any]
    description: str
    reason: str
    created_at: str = field(default_factory=utc_now_iso)
    expires_at_monotonic: float = field(default_factory=lambda: time.monotonic() + 60.0)
    expires_in_seconds: int = 60

    def is_expired(self) -> bool:
        return time.monotonic() >= self.expires_at_monotonic

    def to_dict(self) -> dict[str, Any]:
        remaining = max(0, int(self.expires_at_monotonic - time.monotonic()))
        return {
            "id": self.id,
            "agent_id": self.agent_id,
            "action": self.action,
            "params": self.params,
            "description": self.description,
            "reason": self.reason,
            "created_at": self.created_at,
            "remaining_seconds": remaining,
        }


class ApprovalManager:
    """Gerencia solicitações de confirmação pendentes no Host."""

    def __init__(self, default_ttl_seconds: int = 60) -> None:
        self.default_ttl_seconds = default_ttl_seconds
        self._pending: dict[str, ApprovalRequest] = {}

    def _purge_expired(self) -> None:
        for req_id, req in list(self._pending.items()):
            if req.is_expired():
                del self._pending[req_id]

    def create(
        self,
        agent_id: str,
        action: str,
        params: dict[str, Any],
        description: str,
        reason: str,
        ttl_seconds: int | None = None,
    ) -> ApprovalRequest:
        self._purge_expired()
        ttl = ttl_seconds or self.default_ttl_seconds
        req = ApprovalRequest(
            id=uuid.uuid4().hex[:12],
            agent_id=agent_id,
            action=action,
            params=dict(params),
            description=description,
            reason=reason,
            expires_at_monotonic=time.monotonic() + ttl,
            expires_in_seconds=ttl,
        )
        self._pending[req.id] = req
        return req

    def pop(self, approval_id: str) -> ApprovalRequest | None:
        self._purge_expired()
        return self._pending.pop(approval_id, None)

    def list_pending(self) -> list[dict[str, Any]]:
        self._purge_expired()
        return [req.to_dict() for req in self._pending.values()]
