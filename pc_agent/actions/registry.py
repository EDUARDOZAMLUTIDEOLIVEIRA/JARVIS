"""Registro baseado em allowlist estrita para o PC Agent (Etapas 1 e 2).

Nenhuma execução arbitrária de shell, PowerShell ou scripts é permitida.
Ações registradas:
- Diagnóstico: system.ping, agent.info
- Sistema: system.info, process.list
- Programas autorizados: app.list_allowed, app.open, app.close
- Janelas: window.list, window.control
"""

from __future__ import annotations

import inspect
import platform
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pc_agent import AGENT_VERSION
from pc_agent.actions.apps import AppControlError, AppController
from pc_agent.actions.audio import (
    audio_play_chunk,
    audio_play_end,
    audio_play_start,
    audio_stop,
    list_output_devices,
)
from pc_agent.actions.desktop import get_clipboard_text, run_safe_shortcut, set_clipboard_text
from pc_agent.actions.discord import control_discord
from pc_agent.actions.files import get_file_info, search_files
from pc_agent.actions.whatsapp import send_whatsapp_message
from pc_agent.actions.media_and_web import control_media, control_power, open_known_folder, open_spotify, open_web_url
from pc_agent.actions.system_info import get_system_info, list_processes
from pc_agent.actions.windows import control_window, get_active_window, list_monitors, list_windows, organize_window
from pc_agent.config import DEFAULT_ALLOWED_APPS, AllowedApp
from shared import ErrorCode, utc_now_iso

ActionHandler = Callable[[dict[str, Any]], Any | Awaitable[Any]]


class ActionError(RuntimeError):
    """Erro controlado ao validar ou executar uma ação autorizada."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ActionRegistry:
    """Allowlist explícita de ações permitidas no PC Principal."""

    def __init__(
        self,
        agent_id: str,
        allowed_apps: tuple[AllowedApp, ...] = DEFAULT_ALLOWED_APPS,
    ) -> None:
        self.agent_id = agent_id
        self.app_controller = AppController(allowed_apps)
        self._started_monotonic = time.monotonic()
        self._started_at = utc_now_iso()
        self._handlers: dict[str, ActionHandler] = {}
        self._register_builtin_actions()

    def register(self, name: str, handler: ActionHandler) -> None:
        if not name or not isinstance(name, str):
            raise ValueError("Nome de ação inválido.")
        self._handlers[name] = handler

    def allowed_actions(self) -> list[str]:
        return sorted(self._handlers.keys())

    async def execute(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        handler = self._handlers.get(action)
        if handler is None:
            raise ActionError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Ação '{action}' não está na allowlist do PC Agent.",
            )
        safe_params = params if isinstance(params, dict) else {}
        try:
            result = handler(safe_params)
            if inspect.isawaitable(result):
                result = await result
        except AppControlError as exc:
            raise ActionError(exc.code, exc.message) from exc
        return result if isinstance(result, dict) else {"value": result}

    def _register_builtin_actions(self) -> None:
        # Etapa 1
        self.register("system.ping", self._action_system_ping)
        self.register("agent.info", self._action_agent_info)
        # Etapa 2
        self.register("system.info", self._action_system_info)
        self.register("process.list", self._action_process_list)
        self.register("app.list_allowed", self._action_app_list_allowed)
        self.register("app.open", self._action_app_open)
        self.register("app.open_any", self._action_app_open_any)
        self.register("app.close", self._action_app_close)
        self.register("app.restart", self._action_app_restart)
        self.register("app.discover", self._action_app_discover)
        self.register("window.list", self._action_window_list)
        self.register("window.active", self._action_window_active)
        self.register("window.control", self._action_window_control)
        self.register("window.organize", self._action_window_organize)
        self.register("monitor.list", self._action_monitor_list)
        # Etapa 2.5 — Mídia, volume, sites, pastas e energia
        self.register("media.control", self._action_media_control)
        self.register("media.open_spotify", self._action_open_spotify)
        self.register("browser.open_url", self._action_open_url)
        self.register("folder.open", self._action_open_folder)
        self.register("power.control", self._action_power_control)
        # Etapa 4 — Reprodução remota de áudio WAV (zero IA / zero GPU)
        self.register("audio.list_outputs", self._action_audio_list_outputs)
        self.register("audio.play_start", self._action_audio_play_start)
        self.register("audio.play_chunk", self._action_audio_play_chunk)
        self.register("audio.play_end", self._action_audio_play_end)
        self.register("audio.stop", self._action_audio_stop)
        # v0.4.0 — Arquivos (somente leitura), atalhos seguros, clipboard e rotinas
        self.register("file.search", self._action_file_search)
        self.register("file.info", self._action_file_info)
        self.register("desktop.shortcut", self._action_desktop_shortcut)
        self.register("clipboard.get", self._action_clipboard_get)
        self.register("clipboard.set", self._action_clipboard_set)
        self.register("batch.run", self._action_batch_run)
        # v0.6.0 — Controle de calls do Discord Desktop (sem self-bot / sem token)
        self.register("discord.control", self._action_discord_control)
        # v0.7.0 — Envio de mensagem no WhatsApp Desktop (confirmação obrigatória)
        self.register("whatsapp.send_message", self._action_whatsapp_send)

    def _action_system_ping(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "pong": True,
            "agent_id": self.agent_id,
            "agent_timestamp": utc_now_iso(),
            "echo": params.get("echo"),
        }

    def _action_agent_info(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "agent_version": AGENT_VERSION,
            "hostname": socket.gethostname(),
            "platform": platform.system(),
            "platform_release": platform.release(),
            "python_version": platform.python_version(),
            "started_at": self._started_at,
            "uptime_seconds": round(time.monotonic() - self._started_monotonic, 2),
            "allowed_actions": self.allowed_actions(),
            "allowed_apps_count": self.app_controller.list_allowed()["count"],
            "ai_loaded": False,
            "gpu_used": False,
        }

    def _action_system_info(self, _params: dict[str, Any]) -> dict[str, Any]:
        return get_system_info()

    def _action_process_list(self, params: dict[str, Any]) -> dict[str, Any]:
        return list_processes(
            query=str(params.get("query", "")),
            sort_by=str(params.get("sort_by", "memory")),
            limit=int(params.get("limit", 25)),
        )

    def _action_app_list_allowed(self, _params: dict[str, Any]) -> dict[str, Any]:
        return self.app_controller.list_allowed()

    def _action_app_open(self, params: dict[str, Any]) -> dict[str, Any]:
        app_id = str(params.get("app_id", "")).strip()
        if not app_id:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'app_id' é obrigatório.")
        return self.app_controller.open_app(app_id, background=bool(params.get("background", False)))

    def _action_app_open_any(self, params: dict[str, Any]) -> dict[str, Any]:
        name = str(params.get("name", "")).strip()
        if not name:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'name' é obrigatório.")
        return self.app_controller.open_any_app(name, background=bool(params.get("background", True)))

    def _action_app_close(self, params: dict[str, Any]) -> dict[str, Any]:
        app_id = str(params.get("app_id", "")).strip()
        if not app_id:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'app_id' é obrigatório.")
        return self.app_controller.close_app(
            app_id=app_id,
            confirmed=bool(params.get("confirmed", False)),
            force=bool(params.get("force", False)),
        )

    def _action_app_restart(self, params: dict[str, Any]) -> dict[str, Any]:
        app_id = str(params.get("app_id", "")).strip()
        if not app_id:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'app_id' é obrigatório.")
        return self.app_controller.restart_app(
            app_id=app_id,
            confirmed=bool(params.get("confirmed", False)),
            background=bool(params.get("background", False)),
        )

    def _action_app_discover(self, params: dict[str, Any]) -> dict[str, Any]:
        return self.app_controller.discover_installed_apps(
            query=str(params.get("query", "")),
            limit=int(params.get("limit", 80)),
        )

    def _action_window_list(self, params: dict[str, Any]) -> dict[str, Any]:
        return list_windows(
            self.app_controller,
            query=str(params.get("query", "")),
            limit=int(params.get("limit", 40)),
        )

    def _action_window_active(self, _params: dict[str, Any]) -> dict[str, Any]:
        return get_active_window()

    def _action_window_organize(self, params: dict[str, Any]) -> dict[str, Any]:
        if "hwnd" not in params:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'hwnd' é obrigatório.")
        return organize_window(hwnd=int(params["hwnd"]), layout=str(params.get("layout", "center")))

    def _action_monitor_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return list_monitors()

    def _action_window_control(self, params: dict[str, Any]) -> dict[str, Any]:
        if "hwnd" not in params:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'hwnd' é obrigatório.")
        action = str(params.get("action", "")).strip()
        if not action:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'action' é obrigatório.")
        return control_window(
            self.app_controller,
            hwnd=int(params["hwnd"]),
            action=action,
            confirmed=bool(params.get("confirmed", False)),
        )

    def _action_media_control(self, params: dict[str, Any]) -> dict[str, Any]:
        action = str(params.get("action", "")).strip()
        if not action:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'action' é obrigatório.")
        return control_media(action=action, steps=int(params.get("steps", 1)))

    def _action_open_spotify(self, params: dict[str, Any]) -> dict[str, Any]:
        return open_spotify(
            kind=str(params.get("kind", "home")),
            query=str(params.get("query", "")),
            background=bool(params.get("background", True)),
        )

    def _action_open_url(self, params: dict[str, Any]) -> dict[str, Any]:
        url = str(params.get("url", "")).strip()
        if not url:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'url' é obrigatório.")
        return open_web_url(url, background=bool(params.get("background", False)))

    def _action_open_folder(self, params: dict[str, Any]) -> dict[str, Any]:
        folder = str(params.get("folder", "")).strip()
        if not folder:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'folder' é obrigatório.")
        return open_known_folder(folder)

    def _action_power_control(self, params: dict[str, Any]) -> dict[str, Any]:
        action = str(params.get("action", "")).strip()
        if not action:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'action' é obrigatório.")
        return control_power(
            action=action,
            confirmed=bool(params.get("confirmed", False)),
            delay_seconds=int(params.get("delay_seconds", 15)),
        )

    def _action_audio_list_outputs(self, _params: dict[str, Any]) -> dict[str, Any]:
        return list_output_devices()

    def _action_audio_play_start(self, params: dict[str, Any]) -> dict[str, Any]:
        return audio_play_start(
            stream_id=str(params.get("stream_id", "")),
            device_id=params.get("device_id"),
            total_bytes=int(params.get("total_bytes", 0)),
        )

    def _action_audio_play_chunk(self, params: dict[str, Any]) -> dict[str, Any]:
        return audio_play_chunk(
            stream_id=str(params.get("stream_id", "")),
            data_b64=str(params.get("data_b64", "")),
        )

    def _action_audio_play_end(self, params: dict[str, Any]) -> dict[str, Any]:
        return audio_play_end(
            stream_id=str(params.get("stream_id", "")),
            play=bool(params.get("play", True)),
        )

    def _action_audio_stop(self, _params: dict[str, Any]) -> dict[str, Any]:
        return audio_stop()

    def _action_file_search(self, params: dict[str, Any]) -> dict[str, Any]:
        folder = str(params.get("folder", "")).strip()
        if not folder:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'folder' é obrigatório.")
        return search_files(
            folder_key=folder,
            query=str(params.get("query", "")),
            extension=str(params.get("extension", "")),
            limit=int(params.get("limit", 30)),
        )

    def _action_file_info(self, params: dict[str, Any]) -> dict[str, Any]:
        return get_file_info(
            folder_key=str(params.get("folder", "")),
            relative_path=str(params.get("relative_path", "")),
        )

    def _action_desktop_shortcut(self, params: dict[str, Any]) -> dict[str, Any]:
        return run_safe_shortcut(str(params.get("name", "")))

    def _action_clipboard_get(self, params: dict[str, Any]) -> dict[str, Any]:
        return get_clipboard_text(max_chars=int(params.get("max_chars", 4000)))

    def _action_clipboard_set(self, params: dict[str, Any]) -> dict[str, Any]:
        return set_clipboard_text(str(params.get("text", "")))

    def _action_discord_control(self, params: dict[str, Any]) -> dict[str, Any]:
        action = str(params.get("action", "")).strip()
        if not action:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'action' é obrigatório.")
        return control_discord(
            action=action,
            query=str(params.get("query", "")),
            channel_url=str(params.get("channel_url", "")),
            background=bool(params.get("background", True)),
        )

    def _action_whatsapp_send(self, params: dict[str, Any]) -> dict[str, Any]:
        return send_whatsapp_message(
            contact=str(params.get("contact", "")),
            text=str(params.get("text", "")),
            confirmed=bool(params.get("confirmed", False)),
        )

    async def _action_batch_run(self, params: dict[str, Any]) -> dict[str, Any]:
        steps = params.get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > 10:
            raise ActionError(ErrorCode.INVALID_PARAMS, "Parâmetro 'steps' deve ser uma lista de 1 a 10 ações.")
        results: list[dict[str, Any]] = []
        for idx, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                raise ActionError(ErrorCode.INVALID_PARAMS, f"Etapa {idx} inválida.")
            act = str(step.get("action", "")).strip()
            if act == "batch.run":
                raise ActionError(ErrorCode.ACTION_NOT_ALLOWED, "Chamada recursiva de 'batch.run' bloqueada.")
            sub_params = step.get("params") if isinstance(step.get("params"), dict) else {}
            res = await self.execute(act, sub_params)
            results.append({"step": idx, "action": act, "ok": True, "data": res})
        return {"ok": True, "count": len(results), "results": results}
