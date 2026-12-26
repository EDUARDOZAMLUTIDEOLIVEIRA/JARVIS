"""Primitivas de segurança para comunicação local Host <-> PC Agent.

Usa apenas biblioteca padrão Python:
- Tokens aleatórios criptográficos de 256 bits.
- Autenticação mútua HMAC-SHA256 com challenge/nonce e janela anti-replay.
- Comparação em tempo constante (hmac.compare_digest).
- Filtro de endereços IP restrito à rede local privada (RFC1918/ULA/link-local).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import time
from collections.abc import Iterable

from .protocol import PROTOCOL_VERSION


def generate_token(nbytes: int = 32) -> str:
    """Gera um token secreto urlsafe (padrão: 256 bits de entropia)."""
    return secrets.token_urlsafe(nbytes)


def generate_nonce(nbytes: int = 32) -> str:
    """Gera um nonce hexadecimal aleatório (padrão: 256 bits)."""
    return secrets.token_hex(nbytes)


def _compute_hmac(token: str, canonical: str) -> str:
    return hmac.new(
        key=token.encode("utf-8"),
        msg=canonical.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()


def sign_client_auth(
    token: str,
    agent_id: str,
    nonce: str,
    auth_timestamp: int,
    version: str = PROTOCOL_VERSION,
) -> str:
    """Assina a resposta de autenticação do PC Agent ao desafio do Host."""
    canonical = f"client:{agent_id}:{nonce}:{auth_timestamp}:{version}"
    return _compute_hmac(token, canonical)


def sign_server_auth(
    token: str,
    agent_id: str,
    nonce: str,
    server_timestamp: int,
    version: str = PROTOCOL_VERSION,
) -> str:
    """Assina a confirmação do Host (autenticação mútua)."""
    canonical = f"server:{agent_id}:{nonce}:{server_timestamp}:{version}"
    return _compute_hmac(token, canonical)


def verify_client_auth(
    token: str,
    agent_id: str,
    nonce: str,
    auth_timestamp: int,
    signature: str,
    max_skew_seconds: int = 60,
    version: str = PROTOCOL_VERSION,
    now_unix: int | None = None,
) -> bool:
    """Verifica assinatura do PC Agent e proteção contra replay temporal."""
    if not token or not agent_id or not nonce or not signature:
        return False
    if not isinstance(auth_timestamp, int) or isinstance(auth_timestamp, bool):
        return False
    current = int(time.time()) if now_unix is None else now_unix
    if abs(current - auth_timestamp) > max_skew_seconds:
        return False
    expected = sign_client_auth(token, agent_id, nonce, auth_timestamp, version)
    return hmac.compare_digest(expected, str(signature))


def verify_server_auth(
    token: str,
    agent_id: str,
    nonce: str,
    server_timestamp: int,
    signature: str,
    max_skew_seconds: int = 60,
    version: str = PROTOCOL_VERSION,
    now_unix: int | None = None,
) -> bool:
    """Verifica assinatura do Host (evita conectar em servidor falso na LAN)."""
    if not token or not agent_id or not nonce or not signature:
        return False
    if not isinstance(server_timestamp, int) or isinstance(server_timestamp, bool):
        return False
    current = int(time.time()) if now_unix is None else now_unix
    if abs(current - server_timestamp) > max_skew_seconds:
        return False
    expected = sign_server_auth(token, agent_id, nonce, server_timestamp, version)
    return hmac.compare_digest(expected, str(signature))


def is_allowed_lan_ip(
    ip_str: str | None,
    allow_loopback: bool = True,
    extra_allowed_cidrs: Iterable[str] = (),
) -> bool:
    """Retorna True somente se o endereço IP pertencer à rede local permitida."""
    if not ip_str:
        return False
    cleaned = ip_str.strip()
    # Remove zone id de IPv6 link-local (ex: "fe80::1%eth0")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False

    # Desempacota IPv4 mapeado em IPv6 (ex: "::ffff:192.168.1.5")
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if ip.is_loopback:
        return allow_loopback

    if ip.is_private or ip.is_link_local:
        # Exclui explicitamente multicast/unspecified/reserved
        return not (ip.is_multicast or ip.is_unspecified or ip.is_reserved)

    for cidr in extra_allowed_cidrs:
        try:
            network = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            continue
        if ip in network:
            return True

    return False
