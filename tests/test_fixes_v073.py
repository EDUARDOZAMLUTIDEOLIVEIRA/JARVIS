"""Testes das correções v0.7.3: música exata, pesquisa sem '?', voz e fallback."""

from __future__ import annotations

import asyncio

from host.core.approvals import ApprovalManager
from host.core.brain.engine import JarvisBrain
from host.core.brain.router import match_fast_intent
from host.core.state import JarvisStateHub
from host.network.agent_registry import AgentRegistry


def test_music_query_preserves_title_words():
    i1 = match_fast_intent("toca a musica de janeiro a janeiro no spotify")
    assert i1 is not None and i1.tool == "pc.open_spotify"
    assert i1.params["kind"] == "search"
    assert i1.params["query"] == "de janeiro a janeiro"

    i2 = match_fast_intent("toca evidencias do chitaozinho e xororo")
    assert i2 is not None and i2.tool == "pc.open_spotify"
    assert i2.params["query"] == "evidencias do chitaozinho e xororo"

    i3 = match_fast_intent("toca uma musica")
    assert i3 is not None and i3.tool == "pc.open_spotify"
    assert i3.params["kind"] == "playlist"
    assert i3.params["query"] == "11.05"


def test_spoken_questions_without_question_mark_trigger_web_search():
    for q in (
        "quem e albert einstein",
        "o que e buraco negro",
        "onde fica o japao",
        "quanto custa um ps5",
        "me fala sobre a lua",
        "por que o ceu e azul",
    ):
        res = match_fast_intent(q)
        assert res is not None and res.tool == "web.search", f"Não disparou web.search para: {q} -> {res}"


def test_voice_approval_flexible_phrases():
    async def _run():
        hub = JarvisStateHub()
        reg = AgentRegistry()
        approvals = ApprovalManager(default_ttl_seconds=60)
        brain = JarvisBrain(registry=reg, approvals=approvals, state_hub=hub)

        # Caso 1: "sim eu autorizo pode mandar" deve APROVAR
        approvals.create(
            agent_id="pc-principal",
            action="whatsapp.send_message",
            params={"contact": "mae", "text": "boa noite"},
            description="Enviar WhatsApp",
            reason="Confirmar envio",
        )
        r1 = await brain.process_message("sim, eu autorizo, pode mandar!", source="voice")
        assert r1["route"] == "voice_approval"
        assert r1["approved"] is True

        # Caso 2: "nao autorizo" deve NEGAR (prioridade sobre "autorizo")
        approvals.create(
            agent_id="pc-principal",
            action="whatsapp.send_message",
            params={"contact": "mae", "text": "boa noite"},
            description="Enviar WhatsApp",
            reason="Confirmar envio",
        )
        r2 = await brain.process_message("não autorizo, cancela isso", source="voice")
        assert r2["route"] == "voice_approval"
        assert r2["approved"] is False

    asyncio.run(_run())


def test_whatsapp_manual_enter_summary_and_whisper_idle_unload():
    from host.core.brain.engine import _summarize_tool_result_fast
    from host.voice.whisper_stt import FasterWhisperTranscriber

    msg = _summarize_tool_result_fast(
        "pc.whatsapp_send",
        {
            "ok": True,
            "data": {
                "sent": False,
                "needs_manual_enter": True,
                "contact": "mae",
                "message": "Abri a conversa no WhatsApp com o texto preenchido, mas a janela não focou a tempo. Aperte Enter para enviar.",
            },
        },
    )
    assert "enviada" not in msg.lower()
    assert "enter" in msg.lower()

    w = FasterWhisperTranscriber()
    w._model = object()
    w._last_used_monotonic = 1.0
    assert w.maybe_unload_if_idle(idle_seconds=10) is True
    assert w.is_loaded() is False
