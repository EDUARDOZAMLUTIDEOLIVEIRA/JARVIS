"""Testes da Interface Visual J.A.R.V.I.S. e WebSocket em tempo real (/ws/ui)."""

from __future__ import annotations

import asyncio
import json

import httpx
import websockets

from host.core.config import HostConfig
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


async def test_ui_assets_and_token_header_protection():
    port = get_free_port()
    token = generate_token()
    cfg = HostConfig(bind_host="127.0.0.1", port=port, shared_token=token)

    with run_host_server(cfg) as base_url:
        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
            index = await client.get("/")
            assert index.status_code == 200
            assert "J.A.R.V.I.S." in index.text
            assert "/static/styles.css" in index.text
            assert "/static/app.js" in index.text

            css = await client.get("/static/styles.css")
            assert css.status_code == 200
            js = await client.get("/static/app.js")
            assert js.status_code == 200

            conn = await client.get("/api/connection-info")
            assert conn.status_code == 200
            assert conn.json()["port"] == port

            # Sem header X-Jarvis-UI: 1 deve recusar
            denied = await client.post("/api/connection-info/token")
            assert denied.status_code == 403

            allowed = await client.post("/api/connection-info/token", headers={"X-Jarvis-UI": "1"})
            assert allowed.status_code == 200
            assert allowed.json()["token"] == token


async def test_ui_websocket_streams_agent_connection_and_selftest():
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
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws/ui") as ui_ws:
            snapshot_msg = json.loads(await asyncio.wait_for(ui_ws.recv(), timeout=5.0))
            assert snapshot_msg["type"] == "snapshot"
            assert snapshot_msg["snapshot"]["state"]["status"] == "idle"
            assert snapshot_msg["snapshot"]["connected_agents_count"] == 0

            agent = JarvisPCAgent(agent_cfg)
            agent_task = asyncio.create_task(agent.run_forever())
            try:
                await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)

                async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
                    selftest = await client.post("/api/pc/self-test")
                    assert selftest.status_code == 200
                    data = selftest.json()
                    assert data["ok"] is True
                    assert data["info"]["ai_loaded"] is False
                    assert data["info"]["gpu_used"] is False

                seen_statuses: set[str] = set()
                seen_agent_connected = False
                for _ in range(15):
                    try:
                        raw = await asyncio.wait_for(ui_ws.recv(), timeout=0.6)
                    except asyncio.TimeoutError:
                        break
                    msg = json.loads(raw)
                    if msg.get("type") == "state":
                        seen_statuses.add(msg["state"]["status"])
                    if msg.get("type") == "event" and msg["event"]["type"] == "agent.connected":
                        seen_agent_connected = True

                assert seen_agent_connected
                assert "executing" in seen_statuses
                assert "responding" in seen_statuses
            finally:
                agent.request_stop()
                await asyncio.wait_for(agent_task, timeout=5.0)
