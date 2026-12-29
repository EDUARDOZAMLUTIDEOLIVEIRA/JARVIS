"""Controle seguro de janelas no Windows 11 via pywin32 (Win32 API)."""

from __future__ import annotations

import platform
from typing import Any

import psutil

from pc_agent.actions.apps import AppControlError, AppController
from shared.protocol import ErrorCode

if platform.system() == "Windows":
    import win32con
    import win32gui
    import win32process
else:  # pragma: no cover
    win32con = None
    win32gui = None
    win32process = None

SUPPORTED_WINDOW_ACTIONS = {"focus", "minimize", "maximize", "restore", "close"}


def _window_state(hwnd: int) -> str:
    if win32gui.IsIconic(hwnd):
        return "minimized"
    try:
        if win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED:
            return "maximized"
    except Exception:
        pass
    return "normal"


def _process_name_for_pid(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return ""


def list_windows(app_controller: AppController, query: str = "", limit: int = 40) -> dict[str, Any]:
    """Lista janelas visíveis com título no desktop atual."""
    if win32gui is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Controle de janelas disponível apenas no Windows.")

    safe_query = (query or "").strip().lower()
    safe_limit = max(1, min(int(limit), 100))
    windows: list[dict[str, Any]] = []

    def _callback(hwnd: int, _extra: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            proc_name = _process_name_for_pid(pid)
            if safe_query and safe_query not in title.lower() and safe_query not in proc_name.lower():
                return True
            allowed_app = app_controller.find_app_id_for_process(proc_name)
            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "pid": int(pid),
                    "process_name": proc_name,
                    "state": _window_state(hwnd),
                    "allowed_app_id": allowed_app.id if allowed_app else None,
                    "can_close": bool(allowed_app and allowed_app.allow_close),
                }
            )
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_callback, None)
    return {
        "total_matched": len(windows),
        "query": safe_query,
        "windows": windows[:safe_limit],
    }


def control_window(
    app_controller: AppController,
    hwnd: int,
    action: str,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Executa uma operação segura sobre uma janela existente do Windows."""
    if win32gui is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Controle de janelas disponível apenas no Windows.")

    op = (action or "").strip().lower()
    if op not in SUPPORTED_WINDOW_ACTIONS:
        raise AppControlError(
            ErrorCode.INVALID_PARAMS,
            f"Operação de janela inválida: '{action}'. Use uma de: {', '.join(sorted(SUPPORTED_WINDOW_ACTIONS))}.",
        )

    try:
        target_hwnd = int(hwnd)
    except (TypeError, ValueError) as exc:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "Parâmetro 'hwnd' deve ser um inteiro.") from exc

    if not win32gui.IsWindow(target_hwnd):
        raise AppControlError(ErrorCode.WINDOW_NOT_FOUND, f"Janela hwnd={target_hwnd} não encontrada.")

    title = (win32gui.GetWindowText(target_hwnd) or "").strip()
    _, pid = win32process.GetWindowThreadProcessId(target_hwnd)
    proc_name = _process_name_for_pid(pid)

    if op == "close":
        allowed_app = app_controller.find_app_id_for_process(proc_name)
        if allowed_app is None or not allowed_app.allow_close:
            raise AppControlError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Fechar a janela '{title}' ({proc_name}) não é permitido pela allowlist.",
            )
        if allowed_app.close_requires_confirmation and not confirmed:
            raise AppControlError(
                ErrorCode.CONFIRMATION_REQUIRED,
                f"Confirmação explícita necessária para fechar a janela '{title}'. Reenvie com confirmed=true.",
            )
        win32gui.PostMessage(target_hwnd, win32con.WM_CLOSE, 0, 0)
    elif op == "minimize":
        win32gui.ShowWindow(target_hwnd, win32con.SW_MINIMIZE)
    elif op == "maximize":
        win32gui.ShowWindow(target_hwnd, win32con.SW_MAXIMIZE)
    elif op == "restore":
        win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
    elif op == "focus":
        if win32gui.IsIconic(target_hwnd):
            win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(target_hwnd)
        except Exception:
            # Windows 11 às vezes bloqueia foco de processo em background; BringWindowToTop é fallback seguro
            win32gui.BringWindowToTop(target_hwnd)

    return {
        "ok": True,
        "hwnd": target_hwnd,
        "title": title,
        "process_name": proc_name,
        "action": op,
        "state": _window_state(target_hwnd) if win32gui.IsWindow(target_hwnd) else "closed",
    }


def get_active_window() -> dict[str, Any]:
    """Identifica a janela em foco no Windows 11."""
    if win32gui is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Disponível apenas no Windows.")
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd or not win32gui.IsWindow(hwnd):
        return {"ok": True, "has_active": False, "window": None}
    title = (win32gui.GetWindowText(hwnd) or "").strip()
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    return {
        "ok": True,
        "has_active": True,
        "window": {
            "hwnd": int(hwnd),
            "title": title,
            "pid": int(pid),
            "process_name": _process_name_for_pid(pid),
            "state": _window_state(hwnd),
        },
    }


def list_monitors() -> dict[str, Any]:
    """Lista monitores conectados (resolução, posição e principal)."""
    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Disponível apenas no Windows.")
    import win32api

    monitors: list[dict[str, Any]] = []
    for idx, (hmon, _hdc, rect) in enumerate(win32api.EnumDisplayMonitors(), start=1):
        info = win32api.GetMonitorInfo(hmon)
        left, top, right, bottom = rect
        monitors.append(
            {
                "index": idx,
                "device": str(info.get("Device", "")),
                "primary": bool(info.get("Flags", 0) & 1),
                "width": right - left,
                "height": bottom - top,
                "rect": [left, top, right, bottom],
            }
        )
    return {"ok": True, "count": len(monitors), "monitors": monitors}


def organize_window(hwnd: int, layout: str) -> dict[str, Any]:
    """Posiciona uma janela em grade segura no monitor principal (left/right/top/bottom/center/fullscreen)."""
    if win32gui is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Disponível apenas no Windows.")
    import win32api

    target = int(hwnd)
    if not win32gui.IsWindow(target):
        raise AppControlError(ErrorCode.WINDOW_NOT_FOUND, f"Janela hwnd={target} não encontrada.")

    mode = (layout or "").strip().lower()
    if mode not in {"left", "right", "top", "bottom", "center", "fullscreen"}:
        raise AppControlError(
            ErrorCode.INVALID_PARAMS,
            "Layout inválido. Use: left, right, top, bottom, center ou fullscreen.",
        )

    mon = win32api.MonitorFromWindow(target, win32con.MONITOR_DEFAULTTONEAREST)
    work = win32api.GetMonitorInfo(mon)["Work"]
    wl, wt, wr, wb = work
    ww, wh = wr - wl, wb - wt

    win32gui.ShowWindow(target, win32con.SW_RESTORE)
    if mode == "left":
        x, y, w, h = wl, wt, ww // 2, wh
    elif mode == "right":
        x, y, w, h = wl + ww // 2, wt, ww // 2, wh
    elif mode == "top":
        x, y, w, h = wl, wt, ww, wh // 2
    elif mode == "bottom":
        x, y, w, h = wl, wt + wh // 2, ww, wh // 2
    elif mode == "center":
        w, h = int(ww * 0.72), int(wh * 0.78)
        x, y = wl + (ww - w) // 2, wt + (wh - h) // 2
    else:
        win32gui.ShowWindow(target, win32con.SW_MAXIMIZE)
        return {"ok": True, "hwnd": target, "layout": mode}

    win32gui.MoveWindow(target, x, y, w, h, True)
    return {"ok": True, "hwnd": target, "layout": mode, "bounds": [x, y, w, h]}
