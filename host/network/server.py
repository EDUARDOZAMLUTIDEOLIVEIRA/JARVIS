"""Servidor FastAPI + WebSocket + Interface Visual do JARVIS Host (Notebook).

As rotas de voz, cérebro, memória, pesquisa web e saúde do host vivem em
`host/network/routers/` para manter o servidor modular e fácil de evoluir.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from host.core.approvals import ApprovalManager
from host.core.autonomy import EmergencyController
from host.core.brain.engine import JarvisBrain
from host.core.config import PROJECT_ROOT, HostConfig
from host.core.state import JarvisStateHub, JarvisStatus
from host.memory.store import MemoryStore
from host.network.agent_registry import AgentCommandError, AgentOfflineError, AgentRegistry, AgentSession
from host.network.routers import brain_router, memory_router, system_router, voice_router, web_router
from host.voice.manager import VoiceManager
from shared import (
    PROTOCOL_VERSION,
    ErrorCode,
    MessageType,
    ProtocolError,
    WSCloseCode,
    build_message,
    decode_message,
    encode_message,
    generate_nonce,
    is_allowed_lan_ip,
    sign_server_auth,
    utc_now_iso,
    verify_client_auth,
)
from shared.runtime import detect_lan_ipv4s, get_bundled_resource_dir

logger = logging.getLogger("jarvis.host.server")


class CommandRequest(BaseModel):
    """Payload REST para despachar uma ação autorizada ao PC Agent."""

    action: str = Field(..., min_length=1, max_length=128)
    params: dict[str, Any] = Field(default_factory=dict)
    timeout: float = Field(default=10.0, gt=0.1, le=120.0)


class AppOpenRequest(BaseModel):
    app_id: str = Field(..., min_length=1, max_length=64)
    background: bool = True


class AppOpenAnyRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    background: bool = True


class ShortcutRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)


class AppCloseRequest(BaseModel):
    app_id: str = Field(..., min_length=1, max_length=64)
    confirmed: bool = False
    force: bool = False


class WindowControlRequest(BaseModel):
    hwnd: int
    action: str = Field(..., min_length=1, max_length=32)
    confirmed: bool = False


class MediaControlRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=32)
    steps: int = Field(default=1, ge=1, le=25)


class OpenUrlRequest(BaseModel):
    url: str = Field(..., min_length=3, max_length=1024)
    background: bool = False


class OpenFolderRequest(BaseModel):
    folder: str = Field(..., min_length=1, max_length=64)


class PowerControlRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=32)
    confirmed: bool = False
    delay_seconds: int = Field(default=15, ge=5, le=300)


def _client_ip_from_scope(client: Any) -> str:
    if client is None:
        return ""
    return getattr(client, "host", "") or ""


def _is_loopback_ip(ip_str: str) -> bool:
    return ip_str in {"127.0.0.1", "::1", "testclient"} or ip_str.startswith("::ffff:127.")


def _resolve_interface_dir() -> Path:
    bundle_root = get_bundled_resource_dir(PROJECT_ROOT)
    candidate = bundle_root / "host" / "interface"
    if candidate.exists():
        return candidate
    return PROJECT_ROOT / "host" / "interface"


def create_app(config: HostConfig) -> FastAPI:
    """Cria a aplicação FastAPI configurada para o Host JARVIS."""
    state_hub = JarvisStateHub()
    approvals = ApprovalManager(default_ttl_seconds=60)
    registry = AgentRegistry(
        heartbeat_interval_seconds=config.heartbeat_interval_seconds,
        heartbeat_timeout_seconds=config.heartbeat_timeout_seconds,
        max_message_bytes=config.max_message_bytes,
        on_change=state_hub.broadcast,
    )
    voice_manager = VoiceManager(
        state_hub=state_hub,
        registry=registry,
        has_pending_approval=lambda: bool(approvals.list_pending()),
    )
    memory = MemoryStore(db_path=config.resolve_path(config.memory_db_path))
    emergency = EmergencyController()
    brain = JarvisBrain(
        registry=registry,
        approvals=approvals,
        state_hub=state_hub,
        memory=memory,
        emergency=emergency,
    )

    async def _handle_voice_text(heard_text: str) -> str:
        acked: list[str] = []

        async def _speak_ack(ack_msg: str) -> None:
            acked.append(ack_msg)
            if voice_manager.tts.is_voice_installed(voice_manager.config.voice_name):
                try:
                    await voice_manager.speak(ack_msg)
                except Exception:
                    pass

        res = await brain.process_message(heard_text, source="voice", on_ack=_speak_ack)
        reply = str(res.get("reply", ""))
        if acked and reply.strip() == acked[0].strip():
            return ""
        return reply

    voice_manager.set_command_callback(_handle_voice_text)
    started_monotonic = time.monotonic()
    started_at = utc_now_iso()
    interface_dir = _resolve_interface_dir()

    async def _idle_memory_reaper() -> None:
        """Descarrega LLM ocioso e dispara lembretes vencidos."""
        while True:
            await asyncio.sleep(30.0)
            try:
                if brain.maybe_unload_if_idle():
                    registry.record_event("host.llm_auto_unloaded", None, {})
                if voice_manager.maybe_unload_whisper_if_idle(180):
                    registry.record_event("host.whisper_auto_unloaded", None, {})
                due_reminders = memory.pop_due_reminders()
                for rem in due_reminders:
                    msg = f"Lembrete: {rem['text']}"
                    registry.record_event("reminder.triggered", None, rem)
                    await state_hub.set_status(
                        JarvisStatus.RESPONDING,
                        activity=msg,
                        detail="Lembrete agendado",
                        source="reminder",
                        auto_idle_seconds=6.0,
                    )
                    if voice_manager.tts.is_voice_installed(voice_manager.config.voice_name):
                        try:
                            await voice_manager.speak(msg)
                        except Exception:
                            pass
            except Exception as exc:
                logger.debug("Falha no loop de manutenção: %s", exc)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(
            "Iniciando JARVIS Host (protocolo v%s) em %s:%d (TLS=%s).",
            PROTOCOL_VERSION,
            config.bind_host,
            config.port,
            config.tls_enabled,
        )
        await registry.start()
        import os

        if (
            os.getenv("JARVIS_DISABLE_VOICE_AUTOSTART") != "1"
            and voice_manager.config.auto_start_listening
            and voice_manager.stt.is_model_installed()
        ):
            try:
                await voice_manager.start_listening()
                logger.info("Escuta de voz iniciada automaticamente (wake word='%s').", voice_manager.config.wake_word)
            except Exception as exc:
                logger.warning("Não foi possível iniciar escuta de voz automaticamente: %s", exc)
        reaper_task = asyncio.create_task(_idle_memory_reaper(), name="jarvis-ram-reaper")
        yield
        logger.info("Encerrando JARVIS Host...")
        reaper_task.cancel()
        try:
            await reaper_task
        except asyncio.CancelledError:
            pass
        if voice_manager.status_dict()["listening"]:
            await voice_manager.stop_listening()
        brain.unload_model()
        await state_hub.close_all()
        await registry.stop()

    def _require_local_api(request: Request) -> None:
        if not config.api_localhost_only:
            return
        client_ip = _client_ip_from_scope(request.client)
        if not is_allowed_lan_ip(client_ip, allow_loopback=True):
            raise HTTPException(status_code=403, detail="Acesso negado fora da rede local.")
        if not _is_loopback_ip(client_ip):
            raise HTTPException(
                status_code=403,
                detail="API de controle do Host restrita ao próprio notebook (localhost).",
            )
        # Proteção CSRF: bloqueia requisições vindas de abas externas no mesmo navegador
        origin = (request.headers.get("origin") or "").strip().lower()
        if origin and not (
            origin.startswith("http://127.0.0.1")
            or origin.startswith("https://127.0.0.1")
            or origin.startswith("http://localhost")
            or origin.startswith("https://localhost")
        ):
            raise HTTPException(status_code=403, detail="Origem externa bloqueada (CSRF).")

    app = FastAPI(
        title="JARVIS Host",
        version=PROTOCOL_VERSION,
        description="Servidor central de orquestração, interface e comunicação do assistente pessoal JARVIS.",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.registry = registry
    app.state.state_hub = state_hub
    app.state.approvals = approvals
    app.state.voice_manager = voice_manager
    app.state.memory = memory
    app.state.emergency = emergency
    app.state.brain = brain
    app.state.require_local_api = _require_local_api

    # Routers modulares
    app.include_router(voice_router)
    app.include_router(brain_router)
    app.include_router(memory_router)
    app.include_router(web_router)
    app.include_router(system_router)

    if interface_dir.exists():
        app.mount("/static", StaticFiles(directory=str(interface_dir)), name="static")

    def _build_snapshot() -> dict[str, Any]:
        agents = registry.list_agents()
        scheme = "wss" if config.tls_enabled else "ws"
        lan_urls = [f"{scheme}://{ip}:{config.port}/ws/agent" for ip in detect_lan_ipv4s()]
        return {
            "service": "jarvis-host",
            "protocol_version": PROTOCOL_VERSION,
            "started_at": started_at,
            "uptime_seconds": round(time.monotonic() - started_monotonic, 2),
            "connected_agents_count": len(agents),
            "agents": agents,
            "recent_events": registry.recent_events(limit=30),
            "state": state_hub.state.to_dict(),
            "lan_urls": lan_urls,
            "allowed_agent_ids": list(config.allowed_agent_ids),
            "pending_approvals": approvals.list_pending(),
            "voice": voice_manager.status_dict(),
            "brain": brain.status_dict(),
            "tls_enabled": config.tls_enabled,
            "port": config.port,
        }

    def _error_status_code(code: str) -> int:
        if code == ErrorCode.ACTION_NOT_ALLOWED.value:
            return 403
        if code == ErrorCode.CONFIRMATION_REQUIRED.value:
            return 409
        if code in {ErrorCode.APP_NOT_FOUND.value, ErrorCode.WINDOW_NOT_FOUND.value}:
            return 404
        return 400

    async def _dispatch_command(
        agent_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        timeout: float = 10.0,
        activity_label: str | None = None,
    ) -> JSONResponse:
        await state_hub.set_status(
            JarvisStatus.EXECUTING,
            activity=activity_label or f"Executando {action}",
            detail=f"Destino: {agent_id}",
            source="command",
        )
        try:
            result = await registry.send_command(
                agent_id=agent_id,
                action=action,
                params=params or {},
                timeout=timeout,
            )
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Concluído: {action}",
                detail=f"RTT: {result['roundtrip_ms']} ms",
                source="command",
                auto_idle_seconds=2.5,
            )
            return JSONResponse(status_code=200, content=result)
        except AgentOfflineError as exc:
            await state_hub.set_status(JarvisStatus.IDLE)
            return JSONResponse(
                status_code=503,
                content={"ok": False, "code": ErrorCode.AGENT_OFFLINE.value, "message": str(exc)},
            )
        except TimeoutError as exc:
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Timeout em {action}",
                detail=str(exc),
                source="command",
                auto_idle_seconds=3.0,
            )
            return JSONResponse(
                status_code=504,
                content={"ok": False, "code": ErrorCode.TIMEOUT.value, "message": str(exc)},
            )
        except AgentCommandError as exc:
            if exc.code == ErrorCode.CONFIRMATION_REQUIRED.value:
                req = approvals.create(
                    agent_id=agent_id,
                    action=action,
                    params=params or {},
                    description=activity_label or f"Executar {action}",
                    reason=exc.message,
                )
                registry.record_event("approval.requested", agent_id, {"action": action, "approval_id": req.id})
                await state_hub.broadcast({"type": "approvals", "approvals": approvals.list_pending()})
                await state_hub.set_status(
                    JarvisStatus.RESPONDING,
                    activity="Aguardando sua autorização",
                    detail=exc.message,
                    source="approval",
                )
                return JSONResponse(
                    status_code=409,
                    content={
                        "ok": False,
                        "code": exc.code,
                        "message": exc.message,
                        "approval": req.to_dict(),
                    },
                )
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Atenção: {action}",
                detail=exc.message,
                source="command",
                auto_idle_seconds=3.0,
            )
            return JSONResponse(
                status_code=_error_status_code(exc.code),
                content={"ok": False, "code": exc.code, "message": exc.message},
            )

    @app.get("/")
    async def ui_index(request: Request):
        _require_local_api(request)
        index_file = interface_dir / "index.html"
        if not index_file.exists():
            return JSONResponse(status_code=200, content={"service": "jarvis-host", "message": "Interface nao encontrada."})
        return FileResponse(str(index_file), media_type="text/html; charset=utf-8")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "jarvis-host",
            "protocol_version": PROTOCOL_VERSION,
            "timestamp": utc_now_iso(),
        }

    @app.get("/api/status")
    async def api_status(request: Request) -> dict[str, Any]:
        _require_local_api(request)
        return _build_snapshot()

    @app.get("/api/connection-info")
    async def api_connection_info(request: Request) -> dict[str, Any]:
        _require_local_api(request)
        scheme = "wss" if config.tls_enabled else "ws"
        return {
            "protocol_version": PROTOCOL_VERSION,
            "port": config.port,
            "tls_enabled": config.tls_enabled,
            "allowed_agent_ids": list(config.allowed_agent_ids),
            "lan_urls": [f"{scheme}://{ip}:{config.port}/ws/agent" for ip in detect_lan_ipv4s()],
            "base_dir": str(PROJECT_ROOT),
        }

    @app.post("/api/connection-info/token")
    async def api_reveal_token(request: Request) -> dict[str, str]:
        _require_local_api(request)
        if request.headers.get("x-jarvis-ui") != "1":
            raise HTTPException(status_code=403, detail="Solicitacao permitida apenas pela interface local.")
        return {"token": config.shared_token}

    @app.get("/api/agents")
    async def api_list_agents(request: Request) -> dict[str, Any]:
        _require_local_api(request)
        return {"agents": registry.list_agents()}

    @app.post("/api/agents/{agent_id}/ping")
    async def api_ping_agent(agent_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        await state_hub.set_status(
            JarvisStatus.EXECUTING,
            activity=f"Testando latência com {agent_id}",
            detail="Enviando ping autenticado pela rede local...",
            source="network",
        )
        try:
            result = await registry.send_ping(agent_id, timeout=5.0)
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Resposta recebida de {agent_id}",
                detail=f"Latência RTT: {result['rtt_ms']} ms",
                source="network",
                auto_idle_seconds=2.5,
            )
            return JSONResponse(status_code=200, content=result)
        except AgentOfflineError as exc:
            await state_hub.set_status(JarvisStatus.IDLE)
            return JSONResponse(
                status_code=503,
                content={"ok": False, "code": ErrorCode.AGENT_OFFLINE.value, "message": str(exc)},
            )
        except TimeoutError as exc:
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Timeout aguardando {agent_id}",
                detail=str(exc),
                source="network",
                auto_idle_seconds=3.0,
            )
            return JSONResponse(
                status_code=504,
                content={"ok": False, "code": ErrorCode.TIMEOUT.value, "message": str(exc)},
            )

    @app.post("/api/agents/{agent_id}/command")
    async def api_send_command(agent_id: str, body: CommandRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(agent_id, body.action, body.params, body.timeout)

    @app.get("/api/agents/{agent_id}/system-info")
    async def api_system_info(agent_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(agent_id, "system.info", {}, 8.0, f"Lendo CPU/RAM/Disco de {agent_id}")

    @app.get("/api/agents/{agent_id}/processes")
    async def api_processes(
        agent_id: str,
        request: Request,
        query: str = "",
        sort_by: str = "memory",
        limit: int = 25,
    ) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "process.list",
            {"query": query, "sort_by": sort_by, "limit": limit},
            8.0,
            f"Consultando processos de {agent_id}",
        )

    @app.get("/api/agents/{agent_id}/apps")
    async def api_list_apps(agent_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(agent_id, "app.list_allowed", {}, 8.0, f"Consultando allowlist de {agent_id}")

    @app.post("/api/agents/{agent_id}/apps/open")
    async def api_open_app(agent_id: str, body: AppOpenRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "app.open",
            {"app_id": body.app_id, "background": body.background},
            10.0,
            f"Abrindo '{body.app_id}' em {agent_id}",
        )

    @app.get("/api/agents/{agent_id}/apps/discover")
    async def api_discover_apps(
        agent_id: str,
        request: Request,
        query: str = "",
        limit: int = 120,
    ) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "app.discover",
            {"query": query, "limit": limit},
            10.0,
            f"Descobrindo apps instalados em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/apps/open-any")
    async def api_open_any_app(agent_id: str, body: AppOpenAnyRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "app.open_any",
            {"name": body.name, "background": body.background},
            10.0,
            f"Abrindo '{body.name}' em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/shortcut")
    async def api_desktop_shortcut(agent_id: str, body: ShortcutRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "desktop.shortcut",
            {"name": body.name},
            6.0,
            f"Atalho '{body.name}' em {agent_id}",
        )

    @app.get("/api/agents/{agent_id}/monitors")
    async def api_list_monitors(agent_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(agent_id, "monitor.list", {}, 6.0, f"Consultando monitores de {agent_id}")

    @app.post("/api/agents/{agent_id}/apps/close")
    async def api_close_app(agent_id: str, body: AppCloseRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "app.close",
            {"app_id": body.app_id, "confirmed": body.confirmed, "force": body.force},
            10.0,
            f"Solicitando fechamento de '{body.app_id}' em {agent_id}",
        )

    @app.get("/api/agents/{agent_id}/windows")
    async def api_list_windows(agent_id: str, request: Request, query: str = "", limit: int = 40) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "window.list",
            {"query": query, "limit": limit},
            8.0,
            f"Listando janelas abertas em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/windows/control")
    async def api_control_window(agent_id: str, body: WindowControlRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "window.control",
            {"hwnd": body.hwnd, "action": body.action, "confirmed": body.confirmed},
            8.0,
            f"Ajustando janela ({body.action}) em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/media")
    async def api_media_control(agent_id: str, body: MediaControlRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "media.control",
            {"action": body.action, "steps": body.steps},
            6.0,
            f"Controle de mídia/volume ({body.action}) em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/open-url")
    async def api_open_url(agent_id: str, body: OpenUrlRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "browser.open_url",
            {"url": body.url, "background": body.background},
            8.0,
            f"Abrindo site em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/open-folder")
    async def api_open_folder(agent_id: str, body: OpenFolderRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "folder.open",
            {"folder": body.folder},
            8.0,
            f"Abrindo pasta '{body.folder}' em {agent_id}",
        )

    @app.post("/api/agents/{agent_id}/power")
    async def api_power_control(agent_id: str, body: PowerControlRequest, request: Request) -> JSONResponse:
        _require_local_api(request)
        return await _dispatch_command(
            agent_id,
            "power.control",
            {"action": body.action, "confirmed": body.confirmed, "delay_seconds": body.delay_seconds},
            8.0,
            f"Energia do PC ({body.action}) em {agent_id}",
        )

    @app.get("/api/approvals")
    async def api_list_approvals(request: Request) -> dict[str, Any]:
        _require_local_api(request)
        return {"approvals": approvals.list_pending()}

    @app.post("/api/approvals/{approval_id}/approve")
    async def api_approve_request(approval_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        req = approvals.pop(approval_id)
        if req is None:
            return JSONResponse(status_code=404, content={"ok": False, "message": "Solicitação não encontrada ou expirada."})
        registry.record_event("approval.approved", req.agent_id, {"action": req.action, "approval_id": req.id})
        await state_hub.broadcast({"type": "approvals", "approvals": approvals.list_pending()})
        approved_params = dict(req.params)
        approved_params["confirmed"] = True
        return await _dispatch_command(req.agent_id, req.action, approved_params, 10.0, f"Autorizado: {req.action}")

    @app.post("/api/approvals/{approval_id}/deny")
    async def api_deny_request(approval_id: str, request: Request) -> JSONResponse:
        _require_local_api(request)
        req = approvals.pop(approval_id)
        if req is None:
            return JSONResponse(status_code=404, content={"ok": False, "message": "Solicitação não encontrada ou expirada."})
        registry.record_event("approval.denied", req.agent_id, {"action": req.action, "approval_id": req.id})
        await state_hub.broadcast({"type": "approvals", "approvals": approvals.list_pending()})
        await state_hub.set_status(
            JarvisStatus.RESPONDING,
            activity="Ação cancelada por você",
            detail=f"Negado: {req.action}",
            source="approval",
            auto_idle_seconds=2.5,
        )
        return JSONResponse(status_code=200, content={"ok": True, "denied": True, "approval_id": req.id})

    @app.post("/api/pc/self-test")
    async def api_pc_self_test(request: Request) -> JSONResponse:
        """Executa diagnóstico real (ping + agent.info) no primeiro PC conectado."""
        _require_local_api(request)
        agents = registry.list_agents()
        if not agents:
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity="Nenhum PC Principal conectado",
                detail="Abra o JARVIS-PCAgent.exe no PC Principal usando o IP e token deste Host.",
                source="self-test",
                auto_idle_seconds=4.0,
            )
            return JSONResponse(
                status_code=503,
                content={"ok": False, "code": ErrorCode.AGENT_OFFLINE.value, "message": "Nenhum agente conectado no momento."},
            )

        agent_id = agents[0]["agent_id"]
        await state_hub.set_status(
            JarvisStatus.EXECUTING,
            activity=f"Verificando canal seguro com {agent_id}",
            detail="Etapa 1/2: Medindo latência RTT...",
            source="self-test",
        )
        try:
            ping = await registry.send_ping(agent_id, timeout=5.0)
            await state_hub.set_status(
                JarvisStatus.EXECUTING,
                activity=f"Consultando metadados de {agent_id}",
                detail=f"Etapa 2/2: RTT {ping['rtt_ms']} ms — checando modo leve...",
                source="self-test",
            )
            info = await registry.send_command(agent_id=agent_id, action="agent.info", timeout=5.0)
            summary = (
                f"Online ({ping['rtt_ms']} ms) · IA no PC: "
                f"{'não' if not info['data'].get('ai_loaded') else 'sim'} · GPU no PC: "
                f"{'não' if not info['data'].get('gpu_used') else 'sim'}"
            )
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"Comunicação com {agent_id} validada",
                detail=summary,
                source="self-test",
                auto_idle_seconds=4.0,
            )
            return JSONResponse(status_code=200, content={"ok": True, "agent_id": agent_id, "ping": ping, "info": info["data"]})
        except (AgentOfflineError, TimeoutError, AgentCommandError) as exc:
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity="Falha no diagnóstico do PC",
                detail=str(exc),
                source="self-test",
                auto_idle_seconds=4.0,
            )
            return JSONResponse(status_code=503, content={"ok": False, "message": str(exc)})

    @app.websocket("/ws/ui")
    async def ws_ui_endpoint(websocket: WebSocket) -> None:
        client_ip = _client_ip_from_scope(websocket.client)
        if config.api_localhost_only and not _is_loopback_ip(client_ip):
            await websocket.close(code=WSCloseCode.FORBIDDEN_IP, reason="UI restrita ao notebook")
            return

        await websocket.accept()
        await state_hub.register_client(websocket)
        try:
            await websocket.send_json({"type": "snapshot", "snapshot": _build_snapshot()})
            while True:
                msg = await websocket.receive_json()
                if isinstance(msg, dict) and msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong", "timestamp": utc_now_iso()})
                elif isinstance(msg, dict) and msg.get("type") == "request_snapshot":
                    await websocket.send_json({"type": "snapshot", "snapshot": _build_snapshot()})
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            await state_hub.unregister_client(websocket)

    @app.websocket("/ws/agent")
    async def ws_agent_endpoint(websocket: WebSocket) -> None:
        remote_ip = _client_ip_from_scope(websocket.client)

        if not is_allowed_lan_ip(
            remote_ip,
            allow_loopback=config.allow_loopback,
            extra_allowed_cidrs=config.extra_allowed_cidrs,
        ):
            logger.warning("Conexão WebSocket recusada de IP não permitido: %s", remote_ip)
            registry.record_event("auth.ip_blocked", None, {"remote_ip": remote_ip})
            await websocket.close(code=WSCloseCode.FORBIDDEN_IP, reason="IP not allowed")
            return

        await websocket.accept()
        session: AgentSession | None = None

        try:
            nonce = generate_nonce()
            challenge_msg = build_message(
                MessageType.AUTH_CHALLENGE,
                payload={"nonce": nonce, "protocol_version": PROTOCOL_VERSION},
            )
            await websocket.send_text(encode_message(challenge_msg, max_bytes=config.max_message_bytes))

            try:
                raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=config.auth_timeout_seconds)
            except asyncio.TimeoutError:
                logger.warning("Timeout de autenticação para %s.", remote_ip)
                registry.record_event("auth.timeout", None, {"remote_ip": remote_ip})
                await websocket.close(code=WSCloseCode.AUTH_TIMEOUT, reason="Auth timeout")
                return

            try:
                auth_msg = decode_message(raw_auth, max_bytes=config.max_message_bytes)
            except ProtocolError as exc:
                logger.warning("Mensagem de autenticação inválida de %s: %s", remote_ip, exc.message)
                await websocket.close(code=WSCloseCode.UNAUTHORIZED, reason=exc.code.value)
                return

            if auth_msg["type"] != MessageType.AUTH_RESPONSE.value:
                logger.warning("Tipo inesperado no handshake de %s: %s", remote_ip, auth_msg["type"])
                await websocket.close(code=WSCloseCode.UNAUTHORIZED, reason="Expected auth.response")
                return

            payload = auth_msg["payload"]
            agent_id = str(payload.get("agent_id", "")).strip()
            auth_ts = payload.get("auth_timestamp")
            signature = str(payload.get("signature", ""))
            metadata = payload.get("metadata", {})
            if not isinstance(metadata, dict):
                metadata = {}

            if agent_id not in config.allowed_agent_ids:
                logger.warning("Agente não autorizado '%s' tentou conectar de %s.", agent_id, remote_ip)
                registry.record_event("auth.agent_denied", agent_id, {"remote_ip": remote_ip})
                err_msg = build_message(
                    MessageType.ERROR,
                    payload={"code": ErrorCode.UNAUTHORIZED.value, "message": "Agente não autorizado."},
                    msg_id=auth_msg["id"],
                )
                await websocket.send_text(encode_message(err_msg, max_bytes=config.max_message_bytes))
                await websocket.close(code=WSCloseCode.UNAUTHORIZED, reason="Agent not allowed")
                return

            if not verify_client_auth(
                token=config.shared_token,
                agent_id=agent_id,
                nonce=nonce,
                auth_timestamp=auth_ts,
                signature=signature,
                max_skew_seconds=config.auth_max_clock_skew_seconds,
            ):
                logger.warning("Falha de assinatura HMAC do agente '%s' (%s).", agent_id, remote_ip)
                registry.record_event("auth.invalid_signature", agent_id, {"remote_ip": remote_ip})
                err_msg = build_message(
                    MessageType.ERROR,
                    payload={"code": ErrorCode.UNAUTHORIZED.value, "message": "Falha de autenticação."},
                    msg_id=auth_msg["id"],
                )
                await websocket.send_text(encode_message(err_msg, max_bytes=config.max_message_bytes))
                await websocket.close(code=WSCloseCode.UNAUTHORIZED, reason="Invalid signature")
                return

            server_ts = int(time.time())
            server_sig = sign_server_auth(
                token=config.shared_token,
                agent_id=agent_id,
                nonce=nonce,
                server_timestamp=server_ts,
            )
            ok_msg = build_message(
                MessageType.AUTH_OK,
                payload={
                    "agent_id": agent_id,
                    "server_timestamp": server_ts,
                    "server_signature": server_sig,
                    "heartbeat_interval_seconds": config.heartbeat_interval_seconds,
                    "heartbeat_timeout_seconds": config.heartbeat_timeout_seconds,
                },
                msg_id=auth_msg["id"],
            )

            session = AgentSession(
                agent_id=agent_id,
                websocket=websocket,
                remote_ip=remote_ip,
                metadata=metadata,
            )
            await session.send_json_message(ok_msg, max_bytes=config.max_message_bytes)
            await registry.register(session)
            await state_hub.set_status(
                JarvisStatus.RESPONDING,
                activity=f"{agent_id} conectado",
                detail=f"Autenticação mútua concluída ({remote_ip})",
                source="network",
                auto_idle_seconds=3.0,
            )

            while True:
                raw = await websocket.receive_text()
                try:
                    msg = decode_message(raw, max_bytes=config.max_message_bytes)
                except ProtocolError as exc:
                    logger.warning("Mensagem inválida de '%s': %s", agent_id, exc.message)
                    err = build_message(
                        MessageType.ERROR,
                        payload={"code": exc.code.value, "message": exc.message},
                    )
                    await session.send_json_message(err, max_bytes=config.max_message_bytes)
                    continue

                session.mark_activity()
                msg_type = msg["type"]
                msg_id = msg["id"]

                if msg_type == MessageType.PONG.value:
                    rtt = session.record_pong(msg_id)
                    session.resolve_pending(msg_id, msg)
                    if rtt is not None:
                        await state_hub.broadcast({"type": "agents", "agents": registry.list_agents()})
                elif msg_type == MessageType.PING.value:
                    pong = build_message(MessageType.PONG, payload={"echo": msg["payload"]}, msg_id=msg_id)
                    await session.send_json_message(pong, max_bytes=config.max_message_bytes)
                elif msg_type in (MessageType.RESULT.value, MessageType.ERROR.value):
                    if not session.resolve_pending(msg_id, msg):
                        logger.debug("Resposta sem requisição pendente de '%s' (id=%s).", agent_id, msg_id)
                elif msg_type == MessageType.EVENT.value:
                    event_name = str(msg["payload"].get("event", "unknown"))
                    logger.info("Evento de '%s': %s", agent_id, event_name)
                    registry.record_event(f"agent.event.{event_name}", agent_id, msg["payload"])
                else:
                    err = build_message(
                        MessageType.ERROR,
                        payload={
                            "code": ErrorCode.INVALID_MESSAGE.value,
                            "message": f"Tipo '{msg_type}' não aceito do agente após autenticação.",
                        },
                        msg_id=msg_id,
                    )
                    await session.send_json_message(err, max_bytes=config.max_message_bytes)

        except WebSocketDisconnect as exc:
            if session is not None:
                await registry.unregister(session, reason=f"ws_disconnect_{exc.code}")
        except Exception as exc:
            logger.exception("Erro na sessão WebSocket (%s): %s", remote_ip, exc)
            if session is not None:
                await registry.unregister(session, reason="server_error")
            else:
                try:
                    await websocket.close(code=1011, reason="Internal error")
                except Exception:
                    pass

    return app
