"""Testes unitários do protocolo JSON v1."""

from __future__ import annotations

import json

import pytest

from shared.protocol import (
    PROTOCOL_VERSION,
    ErrorCode,
    MessageType,
    ProtocolError,
    build_message,
    decode_message,
    encode_message,
)


def test_build_encode_decode_roundtrip():
    msg = build_message(MessageType.COMMAND, payload={"action": "system.ping", "params": {"echo": "jarvis"}})
    raw = encode_message(msg)
    parsed = decode_message(raw)

    assert parsed["version"] == PROTOCOL_VERSION
    assert parsed["type"] == "command"
    assert parsed["id"] == msg["id"]
    assert parsed["payload"]["action"] == "system.ping"


def test_decode_rejects_invalid_envelopes():
    with pytest.raises(ProtocolError) as exc:
        decode_message("{nao json")
    assert exc.value.code == ErrorCode.INVALID_MESSAGE

    with pytest.raises(ProtocolError) as exc:
        decode_message(json.dumps({"version": "2.0", "type": "ping", "id": "1", "timestamp": "t", "payload": {}}))
    assert exc.value.code == ErrorCode.UNSUPPORTED_VERSION

    with pytest.raises(ProtocolError) as exc:
        decode_message(json.dumps({"version": PROTOCOL_VERSION, "type": "exec.shell", "id": "1", "timestamp": "t", "payload": {}}))
    assert exc.value.code == ErrorCode.INVALID_MESSAGE

    with pytest.raises(ProtocolError) as exc:
        decode_message(json.dumps({"version": PROTOCOL_VERSION, "type": "ping", "id": "1", "timestamp": "t"}))
    assert exc.value.code == ErrorCode.INVALID_MESSAGE


def test_message_size_limit():
    msg = build_message(MessageType.EVENT, payload={"data": "x" * 1024})
    with pytest.raises(ProtocolError) as exc:
        encode_message(msg, max_bytes=128)
    assert exc.value.code == ErrorCode.MESSAGE_TOO_LARGE

    with pytest.raises(ProtocolError) as exc:
        decode_message("a" * 256, max_bytes=128)
    assert exc.value.code == ErrorCode.MESSAGE_TOO_LARGE
