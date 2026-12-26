"""Testes da atualização PC Agent v0.4.0 — background/foreground, arquivos, monitores, atalhos e rotinas."""

from __future__ import annotations

import asyncio

import httpx

from host.core.brain.router import match_fast_intent
from host.core.config import HostConfig
from pc_agent import AGENT_VERSION
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def test_router_background_vs_foreground_and_youtube_video():
    # Vídeo pedido explicitamente para assistir -> YouTube em PRIMEIRO plano (background=False)
    vid = match_fast_intent("coloque um video de minecraft do JVNQ para eu assistir")
    assert vid is not None
    assert vid.tool == "pc.open_url"
    assert "youtube.com/results" in vid.params["url"]
    assert vid.params["background"] is False

    # Netflix -> PRIMEIRO plano
    nf = match_fast_intent("abra a Netflix")
    assert nf is not None and nf.tool == "pc.open_url"
    assert nf.params["background"] is False

    # GitHub (sem pedir para ver) -> SEGUNDO plano
    gh = match_fast_intent("abre o github")
    assert gh is not None and gh.tool == "pc.open_url"
    assert gh.params["background"] is True

    # App sem pedir para ver -> SEGUNDO plano
    calc = match_fast_intent("abre a calculadora")
    assert calc is not None and calc.tool == "pc.open_app"
    assert calc.params["background"] is True

    # App pedindo para ver -> PRIMEIRO plano
    calc_vis = match_fast_intent("abre a calculadora para eu ver")
    assert calc_vis is not None and calc_vis.tool == "pc.open_app"
    assert calc_vis.params["background"] is False

    # v0.5.0: App universal (fora da allowlist fixa) -> pc.open_any_app em 2º plano
    disc = match_fast_intent("abre o discord")
    assert disc is not None
    assert disc.tool == "pc.open_any_app"
    assert disc.params["background"] is True
    assert "discord" in disc.params["name"].lower()

    # v0.6.2: WhatsApp abre o app Desktop (só abre Web se pedir explicitamente "whatsapp web")
    wa = match_fast_intent("abre o whatsapp")
    assert wa is not None and wa.tool == "pc.open_any_app" and wa.params["name"] == "WhatsApp"
    wa_web = match_fast_intent("abre o whatsapp web")
    assert wa_web is not None and wa_web.tool == "pc.open_url" and "web.whatsapp.com" in wa_web.params["url"]

    # v0.5.0: Domínio arbitrário -> pc.open_url
    wiki = match_fast_intent("abre wikipedia.org")
    assert wiki is not None
    assert wiki.tool == "pc.open_url"
    assert "wikipedia.org" in wiki.params["url"]
    assert wiki.params["background"] is True

    # v0.5.0: Lembrete por voz/texto -> reminder.add
    rem = match_fast_intent("me lembra daqui 10 minutos de beber agua")
    assert rem is not None
    assert rem.tool == "reminder.add"
    assert "due_at_iso" in rem.params
    assert "beber agua" in rem.params["text"].lower()


async def test_agent_v040_new_actions_and_security(tmp_path):
    port = get_free_port()
    token = generate_token()
    host_cfg = HostConfig(
        bind_host="127.0.0.1",
        port=port,
        shared_token=token,
        memory_db_path=str(tmp_path / "v040.sqlite3"),
    )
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
            async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
                info = await client.post("/api/agents/pc-principal/command", json={"action": "agent.info"})
                assert info.status_code == 200
                assert info.json()["data"]["agent_version"] == AGENT_VERSION

                # Monitores e janela ativa
                mons = await client.post("/api/agents/pc-principal/command", json={"action": "monitor.list"})
                assert mons.status_code == 200
                assert mons.json()["data"]["count"] >= 1

                active = await client.post("/api/agents/pc-principal/command", json={"action": "window.active"})
                assert active.status_code == 200

                # Descoberta de programas/launchers (somente leitura)
                disc = await client.post("/api/agents/pc-principal/command", json={"action": "app.discover", "params": {"limit": 10}})
                assert disc.status_code == 200
                assert disc.json()["data"]["ok"] is True

                # Busca de arquivos em pasta autorizada + bloqueio de path traversal
                fsearch = await client.post("/api/agents/pc-principal/command", json={"action": "file.search", "params": {"folder": "home", "limit": 5}})
                assert fsearch.status_code == 200

                ftrav = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "file.info", "params": {"folder": "downloads", "relative_path": "..\\..\\Windows\\System32\\cmd.exe"}},
                )
                assert ftrav.status_code == 403

                # Atalho fora da allowlist bloqueado
                bad_sc = await client.post("/api/agents/pc-principal/command", json={"action": "desktop.shortcut", "params": {"name": "format_c"}})
                assert bad_sc.status_code == 403

                # v0.5.0: app.open_any deve bloquear shells/ferramentas administrativas
                bad_any = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "app.open_any", "params": {"name": "powershell", "background": True}},
                )
                assert bad_any.status_code == 403

                # Rotina em lote (batch.run) com ações autorizadas
                batch = await client.post(
                    "/api/agents/pc-principal/command",
                    json={
                        "action": "batch.run",
                        "params": {
                            "steps": [
                                {"action": "system.ping", "params": {"echo": "ok1"}},
                                {"action": "monitor.list", "params": {}},
                            ]
                        },
                    },
                )
                assert batch.status_code == 200
                assert batch.json()["data"]["count"] == 2
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)
