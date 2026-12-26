"""Testes de integração reais Host <-> PC Agent (Etapa 1)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import websockets
from websockets.exceptions import ConnectionClosed

from host.core.config import HostConfig
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import MessageType, WSCloseCode, build_message, decode_message, encode_message, generate_token
from tests.conftest import get_free_port, run_host_server


def _make_configs(port: int, token: str, agent_id: str = "pc-principal") -> tuple[HostConfig, AgentConfig]:
    host_cfg = HostConfig(
        bind_host="127.0.0.1",
        port=port,
        shared_token=token,
        allowed_agent_ids=("pc-principal",),
        heartbeat_interval_seconds=1.0,
        heartbeat_timeout_seconds=2.0,
    )
    agent_cfg = AgentConfig(
        host_url=f"ws://127.0.0.1:{port}/ws/agent",
        agent_id=agent_id,
        shared_token=token,
        connect_timeout_seconds=1.5,
        reconnect_initial_delay=0.1,
        reconnect_max_delay=0.3,
        reconnect_jitter_ratio=0.0,
    )
    return host_cfg, agent_cfg


async def test_full_communication_auth_ping_and_commands():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_configs(port, token)

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        task = asyncio.create_task(agent.run_forever())
        try:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)

            async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
                # 1. Health e status do Host
                health = await client.get("/health")
                assert health.status_code == 200
                assert health.json()["status"] == "ok"

                status = await client.get("/api/status")
                assert status.status_code == 200
                data = status.json()
                assert data["connected_agents_count"] == 1
                assert data["agents"][0]["agent_id"] == "pc-principal"

                # 2. Ping de aplicação com medição de RTT real
                ping = await client.post("/api/agents/pc-principal/ping")
                assert ping.status_code == 200
                assert ping.json()["ok"] is True
                assert ping.json()["rtt_ms"] >= 0

                # 3. Comando autorizado: system.ping
                cmd_ping = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "system.ping", "params": {"echo": "ola-jarvis"}},
                )
                assert cmd_ping.status_code == 200
                body = cmd_ping.json()
                assert body["ok"] is True
                assert body["data"]["pong"] is True
                assert body["data"]["echo"] == "ola-jarvis"

                # 4. Comando autorizado: agent.info (confirma modo leve: sem IA / sem GPU)
                cmd_info = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "agent.info"},
                )
                assert cmd_info.status_code == 200
                info = cmd_info.json()["data"]
                assert info["agent_id"] == "pc-principal"
                assert info["ai_loaded"] is False
                assert info["gpu_used"] is False
                assert "system.ping" in info["allowed_actions"]
                assert "agent.info" in info["allowed_actions"]

                # 5. Ação fora da allowlist (tentativa de shell arbitrário) DEVE ser bloqueada
                cmd_blocked = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "shell.exec", "params": {"cmd": "whoami"}},
                )
                assert cmd_blocked.status_code == 403
                assert cmd_blocked.json()["code"] == "ACTION_NOT_ALLOWED"

                # 6. Agente inexistente/offline retorna 503
                offline = await client.post("/api/agents/outro-pc/ping")
                assert offline.status_code == 503
                assert offline.json()["code"] == "AGENT_OFFLINE"
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)


async def test_wrong_token_rejected():
    port = get_free_port()
    host_cfg, _ = _make_configs(port, generate_token())

    with run_host_server(host_cfg) as base_url:
        wrong_cfg = AgentConfig(
            host_url=f"ws://127.0.0.1:{port}/ws/agent",
            agent_id="pc-principal",
            shared_token=generate_token(),  # token diferente
            reconnect_initial_delay=0.2,
            reconnect_max_delay=0.3,
        )
        agent = JarvisPCAgent(wrong_cfg)
        authenticated = await agent._run_session()
        assert authenticated is False

        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
            status = await client.get("/api/status")
            assert status.json()["connected_agents_count"] == 0


async def test_unauthorized_agent_id_rejected():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_configs(port, token, agent_id="pc-nao-autorizado")

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        authenticated = await agent._run_session()
        assert authenticated is False

        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
            status = await client.get("/api/status")
            assert status.json()["connected_agents_count"] == 0


async def test_invalid_handshake_message_closed():
    port = get_free_port()
    host_cfg, _ = _make_configs(port, generate_token())

    with run_host_server(host_cfg):
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws/agent") as ws:
            challenge = decode_message(await ws.recv())
            assert challenge["type"] == MessageType.AUTH_CHALLENGE.value
            # Envia ping antes de autenticar
            await ws.send(encode_message(build_message(MessageType.PING)))
            with pytest.raises(ConnectionClosed) as exc:
                await ws.recv()
            assert exc.value.rcvd is not None
            assert exc.value.rcvd.code == WSCloseCode.UNAUTHORIZED


async def test_automatic_reconnection_after_host_restart():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_configs(port, token)

    agent = JarvisPCAgent(agent_cfg)
    task = asyncio.create_task(agent.run_forever())
    try:
        # 1. Host ainda offline no início; agente deve aguardar e conectar assim que subir
        await asyncio.sleep(0.2)
        assert not agent.connected_event.is_set()

        with run_host_server(host_cfg) as base_url:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=8.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
                resp = await client.post("/api/agents/pc-principal/ping")
                assert resp.status_code == 200

        # 2. Host caiu; agente deve marcar desconectado
        await asyncio.sleep(0.3)
        assert not agent.connected_event.is_set()

        # 3. Host volta no mesmo endereço; agente deve reconectar automaticamente
        with run_host_server(host_cfg) as base_url:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=8.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
                resp = await client.post(
                    "/api/agents/pc-principal/command",
                    json={"action": "system.ping", "params": {"echo": "reconectado"}},
                )
                assert resp.status_code == 200
                assert resp.json()["data"]["echo"] == "reconectado"
    finally:
        agent.request_stop()
        await asyncio.wait_for(task, timeout=5.0)


async def test_duplicate_agent_session_replaces_old_safely():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_configs(port, token)

    with run_host_server(host_cfg) as base_url:
        agent1 = JarvisPCAgent(agent_cfg)
        task1 = asyncio.create_task(agent1._run_session())
        await asyncio.wait_for(agent1.connected_event.wait(), timeout=5.0)

        agent2 = JarvisPCAgent(agent_cfg)
        task2 = asyncio.create_task(agent2._run_session())
        await asyncio.wait_for(agent2.connected_event.wait(), timeout=5.0)

        # A sessão antiga deve encerrar com REPLACED_BY_NEW_SESSION sem derrubar a nova
        with pytest.raises(ConnectionClosed) as exc:
            await asyncio.wait_for(task1, timeout=5.0)
        assert exc.value.rcvd is not None
        assert exc.value.rcvd.code == WSCloseCode.REPLACED_BY_NEW_SESSION

        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
            status = await client.get("/api/status")
            assert status.json()["connected_agents_count"] == 1
            ping = await client.post("/api/agents/pc-principal/ping")
            assert ping.status_code == 200

        agent2.request_stop()
        await asyncio.wait_for(task2, timeout=5.0)
