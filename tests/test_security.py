"""Testes unitários de segurança: HMAC mútuo, anti-replay e filtro IP LAN."""

from __future__ import annotations

import time

from shared.security import (
    generate_nonce,
    generate_token,
    is_allowed_lan_ip,
    sign_client_auth,
    sign_server_auth,
    verify_client_auth,
    verify_server_auth,
)


def test_mutual_hmac_auth_roundtrip():
    token = generate_token()
    nonce = generate_nonce()
    ts = int(time.time())

    client_sig = sign_client_auth(token, "pc-principal", nonce, ts)
    assert verify_client_auth(token, "pc-principal", nonce, ts, client_sig, now_unix=ts)

    server_sig = sign_server_auth(token, "pc-principal", nonce, ts)
    assert verify_server_auth(token, "pc-principal", nonce, ts, server_sig, now_unix=ts)

    # Assinatura de cliente não pode ser reaproveitada como assinatura do servidor
    assert not verify_server_auth(token, "pc-principal", nonce, ts, client_sig, now_unix=ts)
    assert not verify_client_auth(token, "pc-principal", nonce, ts, server_sig, now_unix=ts)


def test_wrong_token_or_agent_rejected():
    token = generate_token()
    other_token = generate_token()
    nonce = generate_nonce()
    ts = int(time.time())
    sig = sign_client_auth(token, "pc-principal", nonce, ts)

    assert not verify_client_auth(other_token, "pc-principal", nonce, ts, sig, now_unix=ts)
    assert not verify_client_auth(token, "pc-intruso", nonce, ts, sig, now_unix=ts)
    assert not verify_client_auth(token, "pc-principal", generate_nonce(), ts, sig, now_unix=ts)


def test_replay_outside_window_rejected():
    token = generate_token()
    nonce = generate_nonce()
    ts = int(time.time())
    sig = sign_client_auth(token, "pc-principal", nonce, ts)

    assert verify_client_auth(token, "pc-principal", nonce, ts, sig, max_skew_seconds=60, now_unix=ts + 60)
    assert not verify_client_auth(token, "pc-principal", nonce, ts, sig, max_skew_seconds=60, now_unix=ts + 61)
    assert not verify_client_auth(token, "pc-principal", nonce, ts, sig, max_skew_seconds=60, now_unix=ts - 61)


def test_lan_ip_filter():
    assert is_allowed_lan_ip("127.0.0.1", allow_loopback=True)
    assert not is_allowed_lan_ip("127.0.0.1", allow_loopback=False)
    assert is_allowed_lan_ip("192.168.1.42")
    assert is_allowed_lan_ip("10.0.0.5")
    assert is_allowed_lan_ip("172.16.10.20")
    assert is_allowed_lan_ip("::ffff:192.168.0.12")
    assert is_allowed_lan_ip("fe80::1%eth0")

    # IPs públicos e inválidos devem ser bloqueados
    assert not is_allowed_lan_ip("8.8.8.8")
    assert not is_allowed_lan_ip("1.1.1.1")
    assert not is_allowed_lan_ip("200.100.50.25")
    assert not is_allowed_lan_ip("0.0.0.0")
    assert not is_allowed_lan_ip("nao-e-um-ip")
    assert not is_allowed_lan_ip("")

    # CIDR extra explicitamente autorizado
    assert is_allowed_lan_ip("100.64.0.10", extra_allowed_cidrs=("100.64.0.0/10",))
