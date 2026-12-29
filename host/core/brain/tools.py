"""Motor de ferramentas do Cérebro conectado diretamente ao AgentRegistry + Approvals."""

from __future__ import annotations

import asyncio
from typing import Any

from host.core.approvals import ApprovalManager
from host.core.autonomy import get_host_resource_health
from host.core.brain.local_utils import get_current_time_date_pt, safe_calculate_pt
from host.core.state import JarvisStateHub, JarvisStatus
from host.network.agent_registry import AgentCommandError, AgentOfflineError, AgentRegistry
from host.tools.spotify_client import SpotifyService
from host.tools.web_search import research_topic
from shared.protocol import ErrorCode

_spotify = SpotifyService()

# Mapeamento ferramenta do Cérebro -> ação real no PC Agent
TOOL_ACTION_MAP: dict[str, str] = {
    "pc.ping": "system.ping",
    "pc.system_info": "system.info",
    "pc.list_apps": "app.list_allowed",
    "pc.open_app": "app.open",
    "pc.open_any_app": "app.open_any",
    "pc.close_app": "app.close",
    "pc.restart_app": "app.restart",
    "pc.discover_apps": "app.discover",
    "pc.list_processes": "process.list",
    "pc.list_windows": "window.list",
    "pc.active_window": "window.active",
    "pc.organize_window": "window.organize",
    "pc.list_monitors": "monitor.list",
    "pc.media": "media.control",
    "pc.open_spotify": "media.open_spotify",
    "pc.open_url": "browser.open_url",
    "pc.open_folder": "folder.open",
    "pc.power": "power.control",
    "pc.file_search": "file.search",
    "pc.file_info": "file.info",
    "pc.shortcut": "desktop.shortcut",
    "pc.clipboard_get": "clipboard.get",
    "pc.clipboard_set": "clipboard.set",
    "pc.batch_run": "batch.run",
    "pc.discord": "discord.control",
    "pc.whatsapp_send": "whatsapp.send_message",
    "web.search": "__host_web_search__",
    "spotify.current_track": "__host_spotify_current__",
    "spotify.volume": "__host_spotify_volume__",
    "reminder.add": "__host_reminder_add__",
    "host.time_date": "__host_time_date__",
    "host.calc": "__host_calc__",
    "host.health": "__host_health__",
    "host.list_reminders": "__host_list_reminders__",
    "host.repeat_last": "__host_repeat_last__",
}


async def execute_brain_tool(
    tool_name: str,
    params: dict[str, Any],
    agent_id: str,
    registry: AgentRegistry,
    approvals: ApprovalManager,
    state_hub: JarvisStateHub,
    description: str = "",
    memory: Any = None,
) -> dict[str, Any]:
    """Executa uma ferramenta autorizada (local do Host ou remota no PC Principal)."""
    if tool_name == "host.time_date":
        return {"ok": True, "tool": tool_name, "data": get_current_time_date_pt()}
    if tool_name == "host.calc":
        calc_res = safe_calculate_pt(str((params or {}).get("expression", "")))
        return {"ok": bool(calc_res.get("ok")), "tool": tool_name, "data": calc_res, "message": calc_res.get("message", "")}
    if tool_name == "host.health":
        return {"ok": True, "tool": tool_name, "data": get_host_resource_health()}
    if tool_name == "host.list_reminders":
        if memory is None:
            return {"ok": False, "code": ErrorCode.EXECUTION_ERROR.value, "message": "Memória indisponível."}
        items = [r for r in memory.list_reminders() if not r.get("done")]
        return {"ok": True, "tool": tool_name, "data": {"count": len(items), "reminders": items}}
    if tool_name == "reminder.add":
        if memory is None:
            return {"ok": False, "code": ErrorCode.EXECUTION_ERROR.value, "message": "Memória indisponível para lembretes."}
        text = str((params or {}).get("text", "")).strip()
        due_at_iso = str((params or {}).get("due_at_iso", "")).strip()
        if not text or not due_at_iso:
            return {"ok": False, "code": ErrorCode.INVALID_PARAMS.value, "message": "Texto e horário do lembrete são obrigatórios."}
        item = memory.add_reminder(text=text, due_at_iso=due_at_iso)
        return {"ok": True, "tool": tool_name, "data": item}
    if tool_name == "web.search":
        query = str((params or {}).get("query", "")).strip()
        if not query:
            return {"ok": False, "code": ErrorCode.INVALID_PARAMS.value, "message": "Consulta de pesquisa vazia."}
        data = await asyncio.to_thread(research_topic, query, 4, 1)
        return {"ok": bool(data.get("ok")), "tool": tool_name, "data": data}

    if tool_name == "spotify.current_track":
        if not _spotify.is_configured():
            return {"ok": False, "code": "SPOTIFY_NOT_CONFIGURED", "message": "Spotify API ainda não configurada no .env."}
        try:
            data = await asyncio.to_thread(_spotify.current_track)
            return {"ok": bool(data.get("ok")), "tool": tool_name, "data": data}
        except Exception as exc:
            return {"ok": False, "code": ErrorCode.EXECUTION_ERROR.value, "message": str(exc)}

    if tool_name == "spotify.volume":
        if not _spotify.is_configured():
            return {"ok": False, "code": "SPOTIFY_NOT_CONFIGURED", "message": "Spotify API ainda não configurada no .env."}
        try:
            if "delta" in (params or {}):
                data = await asyncio.to_thread(_spotify.adjust_volume, int(params["delta"]))
            else:
                data = await asyncio.to_thread(_spotify.set_volume, int((params or {}).get("percent", 50)))
            if data.get("ok"):
                return {"ok": True, "tool": tool_name, "data": data}
            return {"ok": False, "code": ErrorCode.EXECUTION_ERROR.value, "message": data.get("message", "Erro no volume.")}
        except Exception as exc:
            return {"ok": False, "code": ErrorCode.EXECUTION_ERROR.value, "message": str(exc)}

    if tool_name == "pc.open_spotify" and _spotify.is_configured():
        kind = str((params or {}).get("kind", "home")).strip().lower()
        query = str((params or {}).get("query", "")).strip()
        bg = bool((params or {}).get("background", True))
        api_kind = "playlist" if kind in {"playlist", "collection"} else "track"
        try:
            data = await asyncio.to_thread(_spotify.play_query, query, api_kind)
            if data.get("ok"):
                return {"ok": True, "tool": tool_name, "data": {**data, "mode": "api", "background": True}}
            if data.get("needs_open_app"):
                # Abre o Spotify Desktop SEMPRE em segundo plano por padrão e tenta tocar novamente
                try:
                    await registry.send_command(
                        agent_id=agent_id,
                        action="media.open_spotify",
                        params={"kind": kind, "query": query, "background": bg},
                        timeout=8.0,
                    )
                    await asyncio.sleep(3.5)
                    retry = await asyncio.to_thread(_spotify.play_query, query, api_kind)
                    if retry.get("ok"):
                        return {"ok": True, "tool": tool_name, "data": {**retry, "mode": "api", "background": bg}}
                except Exception:
                    pass
        except Exception:
            # Fallback silencioso para abrir o app Desktop normalmente
            pass

    if tool_name == "pc.open_spotify":
        params = {**(params or {}), "background": bool((params or {}).get("background", True))}

    agent_action = TOOL_ACTION_MAP.get(tool_name)
    if agent_action is None:
        return {
            "ok": False,
            "code": ErrorCode.ACTION_NOT_ALLOWED.value,
            "message": f"Ferramenta desconhecida ou não permitida: '{tool_name}'.",
        }

    try:
        if agent_action == "system.ping":
            res = await registry.send_ping(agent_id, timeout=5.0)
            return {"ok": True, "tool": tool_name, "data": res}

        res = await registry.send_command(
            agent_id=agent_id,
            action=agent_action,
            params=params or {},
            timeout=10.0,
        )
        return {"ok": True, "tool": tool_name, "data": res.get("data", {})}
    except AgentOfflineError as exc:
        return {"ok": False, "code": ErrorCode.AGENT_OFFLINE.value, "message": str(exc)}
    except TimeoutError as exc:
        return {"ok": False, "code": ErrorCode.TIMEOUT.value, "message": str(exc)}
    except AgentCommandError as exc:
        if exc.code == ErrorCode.CONFIRMATION_REQUIRED.value:
            req = approvals.create(
                agent_id=agent_id,
                action=agent_action,
                params=params or {},
                description=description or f"Executar {agent_action}",
                reason=exc.message,
            )
            registry.record_event("approval.requested", agent_id, {"action": agent_action, "approval_id": req.id})
            await state_hub.broadcast({"type": "approvals", "approvals": approvals.list_pending()})
            return {
                "ok": False,
                "code": ErrorCode.CONFIRMATION_REQUIRED.value,
                "message": exc.message,
                "approval": req.to_dict(),
            }
        return {"ok": False, "code": exc.code, "message": exc.message}
