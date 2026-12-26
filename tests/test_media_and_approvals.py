"""Testes da Etapa 2.5 — Mídia, Volume, URLs seguras, Pastas, Energia e Aprovação Humana."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import websockets

from host.core.config import HostConfig
from pc_agent.actions.apps import AppControlError
from pc_agent.actions.media_and_web import validate_web_url
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig
from shared import ErrorCode, generate_token
from tests.conftest import get_free_port, run_host_server


def test_url_validation_allows_http_https_and_blocks_dangerous_schemes():
    assert validate_web_url("youtube.com") == "https://youtube.com"
    assert validate_web_url("https://www.google.com/search?q=pinguim") == "https://www.google.com/search?q=pinguim"
    assert validate_web_url("http://localhost:8080") == "http://localhost:8080"

    for bad in ("file:///C:/Windows/System32/cmd.exe", "javascript:alert(1)", "cmd://whoami", ""):
        with pytest.raises(AppControlError) as exc:
            validate_web_url(bad)
        assert exc.value.code in {ErrorCode.ACTION_NOT_ALLOWED, ErrorCode.INVALID_PARAMS}


async def test_media_power_confirmation_and_approval_queue():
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
            _ = json.loads(await asyncio.wait_for(ui_ws.recv(), timeout=5.0))  # snapshot

            agent = JarvisPCAgent(agent_cfg)
            task = asyncio.create_task(agent.run_forever())
            try:
                await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)
                async with httpx.AsyncClient(base_url=base_url, timeout=8.0) as client:
                    # 1. URL perigosa deve ser bloqueada no agente
                    bad_url = await client.post(
                        "/api/agents/pc-principal/open-url",
                        json={"url": "file:///C:/Windows/notepad.exe"},
                    )
                    assert bad_url.status_code == 403
                    assert bad_url.json()["code"] == "ACTION_NOT_ALLOWED"

                    # 2. Pasta não cadastrada deve ser bloqueada
                    bad_folder = await client.post(
                        "/api/agents/pc-principal/open-folder",
                        json={"folder": "pasta_secreta_inexistente"},
                    )
                    assert bad_folder.status_code == 403

                    # 3. Ação de mídia inválida retorna 400
                    bad_media = await client.post(
                        "/api/agents/pc-principal/media",
                        json={"action": "explodir"},
                    )
                    assert bad_media.status_code == 400

                    # 4. Energia crítica (shutdown) sem confirmação cria solicitação de aprovação humana (409)
                    shut = await client.post(
                        "/api/agents/pc-principal/power",
                        json={"action": "shutdown", "confirmed": False},
                    )
                    assert shut.status_code == 409
                    body = shut.json()
                    assert body["code"] == "CONFIRMATION_REQUIRED"
                    approval_id = body["approval"]["id"]

                    # 5. Confere que está listada em /api/approvals e depois NEGA (para nunca desligar nos testes!)
                    pending = await client.get("/api/approvals")
                    assert pending.status_code == 200
                    assert any(a["id"] == approval_id for a in pending.json()["approvals"])

                    denied = await client.post(f"/api/approvals/{approval_id}/deny")
                    assert denied.status_code == 200
                    assert denied.json()["denied"] is True

                    pending_after = await client.get("/api/approvals")
                    assert pending_after.json()["approvals"] == []

                    # 6. Testa fluxo de aprovar uma ação inofensiva (fechar notepad quando não está aberto)
                    close_req = await client.post(
                        "/api/agents/pc-principal/apps/close",
                        json={"app_id": "notepad", "confirmed": False},
                    )
                    assert close_req.status_code == 409
                    close_approval_id = close_req.json()["approval"]["id"]
                    approved = await client.post(f"/api/approvals/{close_approval_id}/approve")
                    assert approved.status_code == 200
                    assert approved.json()["ok"] is True

                # Confere que o WebSocket da UI recebeu o evento de aprovação em tempo real
                saw_approvals_push = False
                for _ in range(25):
                    try:
                        raw = await asyncio.wait_for(ui_ws.recv(), timeout=0.3)
                    except asyncio.TimeoutError:
                        break
                    msg = json.loads(raw)
                    if msg.get("type") == "approvals":
                        saw_approvals_push = True
                assert saw_approvals_push
            finally:
                agent.request_stop()
                await asyncio.wait_for(task, timeout=5.0)
