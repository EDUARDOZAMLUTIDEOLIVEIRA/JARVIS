"""Contratos compartilhados (protocolo e segurança) entre Host e PC Agent.

Este módulo usa exclusivamente a biblioteca padrão do Python para manter
o PC Agent extremamente leve.
"""

from .protocol import (
    DEFAULT_MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    ErrorCode,
    MessageType,
    ProtocolError,
    WSCloseCode,
    build_message,
    decode_message,
    encode_message,
    utc_now_iso,
)
from .security import (
    generate_nonce,
    generate_token,
    is_allowed_lan_ip,
    sign_client_auth,
    sign_server_auth,
    verify_client_auth,
    verify_server_auth,
)

__all__ = [
    "DEFAULT_MAX_MESSAGE_BYTES",
    "PROTOCOL_VERSION",
    "ErrorCode",
    "MessageType",
    "ProtocolError",
    "WSCloseCode",
    "build_message",
    "decode_message",
    "encode_message",
    "utc_now_iso",
    "generate_nonce",
    "generate_token",
    "is_allowed_lan_ip",
    "sign_client_auth",
    "sign_server_auth",
    "verify_client_auth",
    "verify_server_auth",
]
