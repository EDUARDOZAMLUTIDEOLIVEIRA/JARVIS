"""Testes da Etapa 5 — Cérebro (roteador híbrido tolerante a erros, tool JSON e API)."""

from __future__ import annotations

import asyncio

import httpx

from host.core.brain.engine import _extract_json_tool_call
from host.core.brain.router import match_fast_intent
from host.core.config import HostConfig
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def test_fast_router_handles_informal_pt_and_voice_typos():
    # Música / playlist / variações informais (SEMPRE Spotify, nunca YouTube!)
    i1 = match_fast_intent("toca uma musiquinha da minha playlist")
    assert i1 is not None and i1.tool == "pc.open_spotify" and i1.params["kind"] == "playlist"
    assert i1.params["query"] == "11.05"
    assert "spotify" in i1.ack_text.lower()

    i2 = match_fast_intent("quero ouvir uma musica")
    assert i2 is not None and i2.tool == "pc.open_spotify" and i2.params["kind"] == "playlist"
    assert i2.params["query"] == "11.05"
    assert i2.ack_text.startswith("Ok,")

    i2b = match_fast_intent("toca a musica")
    assert i2b is not None and i2b.tool == "pc.open_spotify" and i2b.params["kind"] == "playlist"
    assert i2b.params["query"] == "11.05"

    i2c = match_fast_intent("para o spotify")
    assert i2c is not None and i2c.tool == "pc.open_spotify" and i2c.params["kind"] == "home"

    assert match_fast_intent("não tocou a música") is None

    i3 = match_fast_intent("pula essa musica")
    assert i3 is not None and i3.tool == "pc.media" and i3.params["action"] == "next"
    assert "próxima" in i3.ack_text.lower()

    i4 = match_fast_intent("aumenta um pouquinho o som ai")
    assert i4 is not None and i4.tool == "pc.media" and i4.params["action"] == "volume_up" and i4.params["steps"] == 2

    i5 = match_fast_intent("abaixa bastante o volume")
    assert i5 is not None and i5.tool == "pc.media" and i5.params["action"] == "volume_down" and i5.params["steps"] == 6

    i6 = match_fast_intent("muta ai")
    assert i6 is not None and i6.tool == "pc.discord" and i6.params["action"] == "mute"

    i6_pc = match_fast_intent("deixa o pc no mudo")
    assert i6_pc is not None and i6_pc.tool == "pc.media" and i6_pc.params["action"] == "mute"

    # Sites, apps, pastas e energia
    i7 = match_fast_intent("abre o youtube")
    assert i7 is not None and i7.tool == "pc.open_url" and i7.params["url"] == "https://www.youtube.com"

    i8 = match_fast_intent("abre a calculadora")
    assert i8 is not None and i8.tool == "pc.open_app" and i8.params["app_id"] == "calculator"

    i9 = match_fast_intent("pesquisa pinguim tem joelho")
    assert i9 is not None and i9.tool == "web.search" and "pinguim" in i9.params["query"]

    i9_google = match_fast_intent("pesquisa no google pinguim tem joelho")
    assert i9_google is not None and i9_google.tool == "pc.open_url" and "google.com/search" in i9_google.params["url"]

    i10 = match_fast_intent("desliga o pc")
    assert i10 is not None and i10.tool == "pc.power" and i10.params["action"] == "shutdown"

    # Frase geral sem ? nem verbo de pesquisa segue para o LLM (None no fast router)
    assert match_fast_intent("me explica o que e um buraco negro") is None


def test_extract_json_tool_call():
    raw = '```json\n{"tool": "pc.system_info", "params": {}, "thought": "Checar RAM"}\n```'
    parsed = _extract_json_tool_call(raw)
    assert parsed is not None
    assert parsed["tool"] == "pc.system_info"
    assert parsed["thought"] == "Checar RAM"

    # Ferramenta fora da allowlist deve ser ignorada
    assert _extract_json_tool_call('{"tool": "pc.shell_exec", "params": {"cmd": "del"}}') is None
    assert _extract_json_tool_call("Olá, senhor. Tudo operacional.") is None


async def test_brain_api_chat_executes_tools_and_requests_approval():
    port = get_free_port()
    token = generate_token()
    host_cfg = HostConfig(bind_host="127.0.0.1", port=port, shared_token=token)
    agent_cfg = AgentConfig(
        host_url=f"ws://127.0.0.1:{port}/ws/agent",
        agent_id="pc-principal",
        shared_token=token,
        connect_timeout_seconds=1.5,
        reconnect_initial_delay=0.1,
    )

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        task = asyncio.create_task(agent.run_forever())
        try:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=90.0) as client:
                # 1. Status do cérebro (confirma llama-cpp-python instalado!)
                st = await client.get("/api/brain/status")
                assert st.status_code == 200
                assert st.json()["library_available"] is True

                # 2. Comando natural: status do PC
                chat_sys = await client.post("/api/brain/chat", json={"message": "como ta a memoria do pc?"})
                assert chat_sys.status_code == 200
                body = chat_sys.json()
                assert body["ok"] is True
                assert body["route"] == "fast_router"
                assert body["tool"] == "pc.system_info"
                assert "RAM" in body["reply"]

                # 3. Comando natural crítico: desliga o pc -> DEVE pedir aprovação humana!
                chat_shut = await client.post("/api/brain/chat", json={"message": "desliga o pc"})
                assert chat_shut.status_code == 200
                shut_body = chat_shut.json()
                assert shut_body["tool"] == "pc.power"
                assert shut_body["tool_result"]["code"] == "CONFIRMATION_REQUIRED"
                approval_id = shut_body["tool_result"]["approval"]["id"]

                # Nega imediatamente (segurança)
                denied = await client.post(f"/api/approvals/{approval_id}/deny")
                assert denied.status_code == 200

                # 4. Pergunta livre sem modelo GGUF retorna fallback educado
                chat_free = await client.post("/api/brain/chat", json={"message": "me explica o que e um buraco negro"})
                assert chat_free.status_code == 200
                assert chat_free.json()["route"] in {"fallback_no_model", "llm_chat"}
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)
