"""Testes da Etapa 8 — Autonomia multi-etapas, emergência e saúde de RAM do Notebook."""

from __future__ import annotations

import asyncio

import httpx

from host.core.autonomy import get_host_resource_health, split_multi_step_command
from host.core.config import HostConfig
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def test_split_multi_step_commands():
    steps = split_multi_step_command("abre o spotify e aumenta o volume")
    assert len(steps) == 2
    assert steps[0].tool == "pc.open_spotify"
    assert steps[0].params["kind"] == "home"
    assert steps[1].tool == "pc.media"
    assert steps[1].params["action"] == "volume_up"

    steps2 = split_multi_step_command("verifica a memoria do pc, depois lista os programas autorizados")
    assert len(steps2) == 2
    assert steps2[0].tool == "pc.system_info"
    assert steps2[1].tool == "pc.list_apps"

    # Comando simples não deve ser dividido
    assert split_multi_step_command("como ta a memoria do pc?") == []
    assert split_multi_step_command("pula essa musica") == []


def test_host_resource_health_snapshot():
    h = get_host_resource_health()
    assert h["host_ram_total_gb"] > 0
    assert h["jarvis_process_ram_mb"] > 0
    assert isinstance(h["memory_pressure"], bool)


async def test_multi_step_execution_and_emergency_stop():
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
            async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
                # 1. Execução real com 2 etapas seguras (system_info + ping)
                multi = await client.post(
                    "/api/brain/chat",
                    json={"message": "como ta a memoria do pc e testa conexao"},
                )
                assert multi.status_code == 200
                body = multi.json()
                assert body["route"] == "multi_step"
                assert len(body["steps"]) == 2
                assert all(s["ok"] for s in body["steps"])

                # 2. Saúde do Notebook e otimização de RAM
                health = await client.get("/api/host/health")
                assert health.status_code == 200
                assert health.json()["resources"]["host_ram_total_gb"] > 0

                opt = await client.post("/api/host/optimize-memory")
                assert opt.status_code == 200
                assert opt.json()["ok"] is True

                # 3. Cria uma aprovação pendente e testa interrupção de emergência limpando tudo
                pend = await client.post(
                    "/api/agents/pc-principal/power",
                    json={"action": "shutdown", "confirmed": False},
                )
                assert pend.status_code == 409

                stop = await client.post("/api/emergency-stop")
                assert stop.status_code == 200
                assert stop.json()["stopped"] is True
                assert stop.json()["approvals_cleared"] >= 1

                after = await client.get("/api/approvals")
                assert after.json()["approvals"] == []
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)
