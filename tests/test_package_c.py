"""Testes do Pacote C — Aprovação por voz, proteção CSRF/Origin e lembretes SQLite."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from host.core.config import HostConfig
from host.memory.store import MemoryStore
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def test_reminders_crud_and_due_trigger(tmp_path: Path):
    store = MemoryStore(db_path=tmp_path / "rem.sqlite3")
    r1 = store.add_reminder("Tomar água", "2020-01-01T10:00:00+00:00")
    r2 = store.add_reminder("Futuro", "2099-01-01T10:00:00+00:00")
    assert r1["status"] == "pending"
    assert len(store.list_reminders(status="pending")) == 2

    due = store.pop_due_reminders(now_iso="2026-12-24T12:00:00+00:00")
    assert len(due) == 1
    assert due[0]["text"] == "Tomar água"
    assert store.pop_due_reminders(now_iso="2026-12-24T12:00:00+00:00") == []

    assert store.delete_reminder(r2["id"]) is True


async def test_csrf_origin_block_and_voice_approval(tmp_path: Path):
    port = get_free_port()
    token = generate_token()
    host_cfg = HostConfig(
        bind_host="127.0.0.1",
        port=port,
        shared_token=token,
        memory_db_path=str(tmp_path / "pkgc.sqlite3"),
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
                # 1. Origem externa deve ser bloqueada (CSRF)
                csrf_blocked = await client.get(
                    "/api/status",
                    headers={"Origin": "https://site-malicioso.exemplo.com"},
                )
                assert csrf_blocked.status_code == 403

                # 2. Aprovação/negação humana por voz/texto
                pend = await client.post(
                    "/api/agents/pc-principal/power",
                    json={"action": "shutdown", "confirmed": False},
                )
                assert pend.status_code == 409

                cancel = await client.post("/api/brain/chat", json={"message": "cancela"})
                assert cancel.status_code == 200
                body = cancel.json()
                assert body["route"] == "voice_approval"
                assert body["approved"] is False

                # Fila de aprovações deve estar vazia
                after = await client.get("/api/approvals")
                assert after.json()["approvals"] == []

                # 3. API de lembretes
                cr = await client.post(
                    "/api/memory/reminders",
                    json={"text": "Revisar JARVIS", "due_at_iso": "2099-05-01T10:00:00+00:00"},
                )
                assert cr.status_code == 200
                rem_id = cr.json()["item"]["id"]
                assert len((await client.get("/api/memory/reminders")).json()["items"]) == 1
                assert (await client.delete(f"/api/memory/reminders/{rem_id}")).status_code == 200
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)
