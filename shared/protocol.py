"""Protocolo JSON bidirecional v1 entre Notebook (Host) e PC Principal (Agent)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

PROTOCOL_VERSION = "1.0"
DEFAULT_MAX_MESSAGE_BYTES = 65_536  # 64 KB


class MessageType(str, Enum):
    """Tipos de mensagem suportados pelo protocolo JARVIS v1."""

    AUTH_CHALLENGE = "auth.challenge"
    AUTH_RESPONSE = "auth.response"
    AUTH_OK = "auth.ok"
    PING = "ping"
    PONG = "pong"
    COMMAND = "command"
    RESULT = "result"
    EVENT = "event"
    ERROR = "error"


class ErrorCode(str, Enum):
    """Códigos padronizados de erro."""

    INVALID_MESSAGE = "INVALID_MESSAGE"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNAUTHORIZED = "UNAUTHORIZED"
    ACTION_NOT_ALLOWED = "ACTION_NOT_ALLOWED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    INVALID_PARAMS = "INVALID_PARAMS"
    APP_NOT_FOUND = "APP_NOT_FOUND"
    WINDOW_NOT_FOUND = "WINDOW_NOT_FOUND"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    TIMEOUT = "TIMEOUT"
    AGENT_OFFLINE = "AGENT_OFFLINE"
    MESSAGE_TOO_LARGE = "MESSAGE_TOO_LARGE"


class WSCloseCode(int, Enum):
    """Códigos de fechamento WebSocket específicos da aplicação (4000-4999)."""

    NORMAL_SHUTDOWN = 4000
    UNAUTHORIZED = 4401
    FORBIDDEN_IP = 4403
    AUTH_TIMEOUT = 4408
    REPLACED_BY_NEW_SESSION = 4409
    MESSAGE_TOO_LARGE = 4413
    HEARTBEAT_TIMEOUT = 4440


class ProtocolError(ValueError):
    """Erro de validação/serialização de mensagem do protocolo."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def utc_now_iso() -> str:
    """Retorna timestamp UTC atual em formato ISO-8601."""
    return datetime.now(timezone.utc).isoformat()


def build_message(
    msg_type: MessageType | str,
    payload: dict[str, Any] | None = None,
    msg_id: str | None = None,
) -> dict[str, Any]:
    """Cria um envelope padronizado de mensagem do protocolo v1."""
    normalized_type = msg_type.value if isinstance(msg_type, MessageType) else str(msg_type)
    if normalized_type not in {m.value for m in MessageType}:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, f"Tipo de mensagem inválido: {normalized_type}")
    return {
        "version": PROTOCOL_VERSION,
        "type": normalized_type,
        "id": msg_id or uuid.uuid4().hex,
        "timestamp": utc_now_iso(),
        "payload": dict(payload) if payload is not None else {},
    }


def encode_message(
    message: dict[str, Any],
    max_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
) -> str:
    """Serializa e valida tamanho máximo de uma mensagem JSON."""
    raw = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > max_bytes:
        raise ProtocolError(
            ErrorCode.MESSAGE_TOO_LARGE,
            f"Mensagem excede o limite de {max_bytes} bytes.",
        )
    return raw


def decode_message(
    raw: str | bytes,
    max_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
) -> dict[str, Any]:
    """Desserializa e valida rigorosamente o envelope de uma mensagem JSON."""
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise ProtocolError(
                ErrorCode.MESSAGE_TOO_LARGE,
                f"Mensagem excede o limite de {max_bytes} bytes.",
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError(ErrorCode.INVALID_MESSAGE, "Encoding UTF-8 inválido.") from exc
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > max_bytes:
            raise ProtocolError(
                ErrorCode.MESSAGE_TOO_LARGE,
                f"Mensagem excede o limite de {max_bytes} bytes.",
            )
        text = raw
    else:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "Formato de mensagem não suportado.")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, f"JSON inválido: {exc.msg}") from exc

    if not isinstance(data, dict):
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "O envelope da mensagem deve ser um objeto JSON.")

    for field in ("version", "type", "id", "timestamp", "payload"):
        if field not in data:
            raise ProtocolError(ErrorCode.INVALID_MESSAGE, f"Campo obrigatório ausente: '{field}'.")

    if data["version"] != PROTOCOL_VERSION:
        raise ProtocolError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"Versão de protocolo não suportada: {data['version']} (esperada: {PROTOCOL_VERSION}).",
        )

    if not isinstance(data["type"], str) or data["type"] not in {m.value for m in MessageType}:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, f"Tipo de mensagem inválido: {data['type']!r}.")

    if not isinstance(data["id"], str) or not data["id"].strip() or len(data["id"]) > 128:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "Campo 'id' inválido.")

    if not isinstance(data["timestamp"], str) or not data["timestamp"].strip():
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "Campo 'timestamp' inválido.")

    if not isinstance(data["payload"], dict):
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "Campo 'payload' deve ser um objeto JSON.")

    return data
