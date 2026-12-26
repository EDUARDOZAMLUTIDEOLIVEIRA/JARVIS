"""Testes automatizados da Etapa 2 — Controle do PC (allowlist, sistema, processos, janelas)."""

from __future__ import annotations

import asyncio

import httpx
import psutil

from host.core.config import HostConfig
from pc_agent.agent import JarvisPCAgent
from pc_agent.config import AgentConfig, AllowedApp
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def _make_stage2_configs(port: int, token: str) -> tuple[HostConfig, AgentConfig]:
    host_cfg = HostConfig(bind_host="127.0.0.1", port=port, shared_token=token)
    agent_cfg = AgentConfig(
        host_url=f"ws://127.0.0.1:{port}/ws/agent",
        agent_id="pc-principal",
        shared_token=token,
        connect_timeout_seconds=1.5,
        reconnect_initial_delay=0.1,
        allowed_apps=(
            AllowedApp(
                id="notepad",
                name="Bloco de Notas",
                executable="notepad.exe",
                process_names=("notepad.exe",),
                allow_close=True,
                close_requires_confirmation=True,
            ),
            AllowedApp(
                id="explorer",
                name="Explorador",
                executable="explorer.exe",
                process_names=("explorer.exe",),
                allow_close=False,
                close_requires_confirmation=True,
            ),
        ),
    )
    return host_cfg, agent_cfg


async def test_system_info_processes_and_windows_via_host():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_stage2_configs(port, token)

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        task = asyncio.create_task(agent.run_forever())
        try:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=8.0) as client:
                # 1. Informações do sistema
                sys_resp = await client.get("/api/agents/pc-principal/system-info")
                assert sys_resp.status_code == 200
                sys_data = sys_resp.json()["data"]
                assert sys_data["memory"]["total_gb"] > 0
                assert sys_data["cpu"]["cores_logical"] >= 1
                assert len(sys_data["disks"]) >= 1
                assert sys_data["gpu_used_by_jarvis"] is False
                assert sys_data["ai_loaded"] is False

                # 2. Lista de processos
                proc_resp = await client.get("/api/agents/pc-principal/processes?limit=10&sort_by=memory")
                assert proc_resp.status_code == 200
                proc_data = proc_resp.json()["data"]
                assert 1 <= len(proc_data["processes"]) <= 10
                assert proc_data["total_matched"] >= len(proc_data["processes"])

                # 3. Allowlist de programas
                apps_resp = await client.get("/api/agents/pc-principal/apps")
                assert apps_resp.status_code == 200
                ids = {a["id"] for a in apps_resp.json()["data"]["apps"]}
                assert ids == {"notepad", "explorer"}

                # 4. Lista de janelas (não deve falhar no Windows)
                win_resp = await client.get("/api/agents/pc-principal/windows?limit=15")
                assert win_resp.status_code == 200
                assert isinstance(win_resp.json()["data"]["windows"], list)

                # 5. Operação inválida de janela deve retornar 400
                bad_win = await client.post(
                    "/api/agents/pc-principal/windows/control",
                    json={"hwnd": 12345, "action": "delete_all"},
                )
                assert bad_win.status_code == 400
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)


async def test_allowlist_and_confirmation_enforced():
    port = get_free_port()
    token = generate_token()
    host_cfg, agent_cfg = _make_stage2_configs(port, token)

    with run_host_server(host_cfg) as base_url:
        agent = JarvisPCAgent(agent_cfg)
        task = asyncio.create_task(agent.run_forever())
        try:
            await asyncio.wait_for(agent.connected_event.wait(), timeout=5.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=8.0) as client:
                # 1. Programa fora da allowlist DEVE ser bloqueado
                denied_open = await client.post(
                    "/api/agents/pc-principal/apps/open",
                    json={"app_id": "powershell"},
                )
                assert denied_open.status_code == 403
                assert denied_open.json()["code"] == "ACTION_NOT_ALLOWED"

                # 2. Explorer tem allow_close=False -> DEVE recusar mesmo com confirmed=true
                denied_explorer = await client.post(
                    "/api/agents/pc-principal/apps/close",
                    json={"app_id": "explorer", "confirmed": True},
                )
                assert denied_explorer.status_code == 403
                assert denied_explorer.json()["code"] == "ACTION_NOT_ALLOWED"

                # 3. Notepad exige confirmação explícita (409 CONFIRMATION_REQUIRED)
                needs_confirm = await client.post(
                    "/api/agents/pc-principal/apps/close",
                    json={"app_id": "notepad", "confirmed": False},
                )
                assert needs_confirm.status_code == 409
                assert needs_confirm.json()["code"] == "CONFIRMATION_REQUIRED"

                # 4. Abrir e fechar um app permitido SOMENTE após confirmed=True
                opened_pids_before = {
                    p.info["pid"]
                    for p in psutil.process_iter(attrs=["pid", "name"])
                    if (p.info.get("name") or "").lower() == "notepad.exe"
                }
                opened = await client.post(
                    "/api/agents/pc-principal/apps/open",
                    json={"app_id": "notepad"},
                )
                assert opened.status_code == 200
                new_pid = opened.json()["data"]["pid"]
                assert opened.json()["data"]["opened"] is True

                # Só fecha se não havia notepad aberto previamente pelo usuário
                if not opened_pids_before:
                    await asyncio.sleep(0.3)
                    closed = await client.post(
                        "/api/agents/pc-principal/apps/close",
                        json={"app_id": "notepad", "confirmed": True, "force": True},
                    )
                    assert closed.status_code == 200
                    assert closed.json()["data"]["closed"] is True
                else:
                    # Encerra apenas o PID que o próprio teste criou
                    try:
                        psutil.Process(new_pid).terminate()
                    except psutil.NoSuchProcess:
                        pass
        finally:
            agent.request_stop()
            await asyncio.wait_for(task, timeout=5.0)
