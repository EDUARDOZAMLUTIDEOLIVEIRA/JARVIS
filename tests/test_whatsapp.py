"""Testes do envio seguro de mensagens no WhatsApp Desktop (v0.7.0)."""

from __future__ import annotations

import asyncio

from host.core.brain.router import match_fast_intent
from pc_agent.actions.registry import ActionError, ActionRegistry
from pc_agent.actions.whatsapp import resolve_whatsapp_contact
from shared.protocol import ErrorCode


def test_whatsapp_router_send_message():
    m1 = match_fast_intent("manda mensagem no whatsapp para mae dizendo que ja cheguei")
    assert m1 is not None and m1.tool == "pc.whatsapp_send"
    assert m1.params["contact"] == "mae"
    assert "ja cheguei" in m1.params["text"]

    m2 = match_fast_intent("envia uma msg pro joao falando boa noite")
    assert m2 is not None and m2.tool == "pc.whatsapp_send"
    assert m2.params["contact"] == "joao"
    assert "boa noite" in m2.params["text"]

    m3 = match_fast_intent("manda um boa noite para a mamãe")
    assert m3 is not None and m3.tool == "pc.whatsapp_send"
    assert m3.params["contact"] == "mamae"
    assert m3.params["text"] == "boa noite"

    m4 = match_fast_intent("manda oi pro joão no whatsapp")
    assert m4 is not None and m4.tool == "pc.whatsapp_send"
    assert m4.params["contact"] == "joao"
    assert m4.params["text"] == "oi"

    m5 = match_fast_intent("mande um boa noite para a mamãe")
    assert m5 is not None and m5.tool == "pc.whatsapp_send"
    assert m5.params["contact"] == "mamae"
    assert m5.params["text"] == "boa noite"


def test_whatsapp_contact_resolution_and_confirmation_required(monkeypatch):
    monkeypatch.setenv("WHATSAPP_CONTACTS", "mae=5511999999999,joao=5511888888888")
    assert resolve_whatsapp_contact("mãe") == ("mãe", "5511999999999")
    assert resolve_whatsapp_contact("5511977776666") == ("5511977776666", "5511977776666")
    assert resolve_whatsapp_contact("desconhecido") is None

    reg = ActionRegistry(agent_id="pc-principal")
    assert "whatsapp.send_message" in reg.allowed_actions()

    async def _run_unconfirmed():
        try:
            await reg.execute("whatsapp.send_message", {"contact": "mae", "text": "oi", "confirmed": False})
        except ActionError as exc:
            assert exc.code == ErrorCode.CONFIRMATION_REQUIRED
            assert "***9999" in exc.message
            return
        raise AssertionError("Era esperado CONFIRMATION_REQUIRED para envio sem confirmação")

    asyncio.run(_run_unconfirmed())
