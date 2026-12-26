"""Testes do controle seguro do Discord Desktop (v0.6.0)."""

from __future__ import annotations

import asyncio

from host.core.brain.router import match_fast_intent
from pc_agent.actions.discord import _parse_hotkey, _to_discord_uri
from pc_agent.actions.registry import ActionError, ActionRegistry
from shared.protocol import ErrorCode


def test_discord_router_intents():
    m1 = match_fast_intent("me muta no discord")
    assert m1 is not None and m1.tool == "pc.discord" and m1.params["action"] == "mute"

    m2 = match_fast_intent("desmuta meu mic")
    assert m2 is not None and m2.tool == "pc.discord" and m2.params["action"] == "mute"

    m3 = match_fast_intent("sai da call")
    assert m3 is not None and m3.tool == "pc.discord" and m3.params["action"] == "disconnect"

    m4 = match_fast_intent("me conecta na call geral")
    assert m4 is not None and m4.tool == "pc.discord"
    assert m4.params["action"] == "join"
    assert m4.params["query"] == "Geral"

    m4b = match_fast_intent("entra na call geral do servidor good game")
    assert m4b is not None and m4b.tool == "pc.discord"
    assert m4b.params["query"] == "Geral"

    m4c = match_fast_intent("me conecta na call gerau do servidor gud game")
    assert m4c is not None and m4c.tool == "pc.discord"
    assert m4c.params["query"] == "Geral"

    m4d = match_fast_intent("entra na call")
    assert m4d is not None and m4d.tool == "pc.discord"
    assert m4d.params["query"] == "Geral"

    m4e = match_fast_intent("me coloca na geral")
    assert m4e is not None and m4e.tool == "pc.discord"
    assert m4e.params["query"] == "Geral"

    for phrase in (
        "me coloque na geral",
        "me colque na calda",
        "me coloca na cow",
        "me coloca na qual",
        "entra no calo",
        "me conecte na ligação do discord",
        "me joga na chamada do discord",
        "entra na cal",
    ):
        res = match_fast_intent(phrase)
        assert res is not None and res.tool == "pc.discord", f"Falhou para: {phrase}"
        assert res.params["action"] == "join" and res.params["query"] == "Geral", f"Falhou para: {phrase}"

    m4f = match_fast_intent("entra na call squad")
    assert m4f is not None and m4f.tool == "pc.discord"
    assert m4f.params["query"] == "squad"

    m5 = match_fast_intent("ensurdece no discord")
    assert m5 is not None and m5.tool == "pc.discord" and m5.params["action"] == "deafen"

    for mute_phrase in ("se muta", "me mute", "muta ai", "me muda", "desmuta ai", "tira do mudo", "desliga o mic"):
        rm = match_fast_intent(mute_phrase)
        assert rm is not None and rm.tool == "pc.discord" and rm.params["action"] == "mute", f"Falhou mute: {mute_phrase}"

    for leave_phrase in ("me tira da call", "saia da ligacao", "desconecte", "sai da sala", "fecha a call"):
        rl = match_fast_intent(leave_phrase)
        assert rl is not None and rl.tool == "pc.discord" and rl.params["action"] == "disconnect", f"Falhou leave: {leave_phrase}"

    # Falsos positivos que NÃO devem tocar música sozinhos
    for non_music in ("eu gosto de replay", "isso e um display", "o spotify nao ta funcionando"):
        rn = match_fast_intent(non_music)
        assert rn is None or rn.tool != "pc.open_spotify", f"Falso positivo de música: {non_music} -> {rn}"


def test_discord_helpers_and_allowlist():
    assert _parse_hotkey("ctrl+alt+shift+d") == (0x11, 0x12, 0x10, 0x44)
    assert _parse_hotkey("f13") == (0x7C,)
    assert _parse_hotkey("tecla_invalida") is None

    assert _to_discord_uri("123456789012345678/987654321098765432") == (
        "discord://discord.com/channels/123456789012345678/987654321098765432"
    )
    assert _to_discord_uri("https://discord.com/channels/123456789012345678/987654321098765432") == (
        "discord://discord.com/channels/123456789012345678/987654321098765432"
    )
    assert _to_discord_uri("javascript:alert(1)") is None

    reg = ActionRegistry(agent_id="pc-principal")
    assert "discord.control" in reg.allowed_actions()

    async def _run_invalid():
        try:
            await reg.execute("discord.control", {"action": "steal_token"})
        except ActionError as exc:
            assert exc.code == ErrorCode.ACTION_NOT_ALLOWED
            return
        raise AssertionError("Era esperado ActionError para ação inválida no Discord")

    asyncio.run(_run_invalid())
