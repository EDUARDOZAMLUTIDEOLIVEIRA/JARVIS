"""Atalhos seguros pré-cadastrados e área de transferência no Windows 11."""

from __future__ import annotations

import ctypes
import platform
import time
from typing import Any

from pc_agent.actions.apps import AppControlError
from shared.protocol import ErrorCode

if platform.system() == "Windows":
    import win32clipboard
    import win32con
else:  # pragma: no cover
    win32clipboard = None
    win32con = None

# Allowlist fechada de atalhos úteis (zero injeção arbitrária de teclas!)
SAFE_SHORTCUTS: dict[str, tuple[int, ...]] = {
    "show_desktop": (0x5B, 0x44),     # Win + D
    "task_view": (0x5B, 0x09),        # Win + Tab
    "alt_tab": (0x12, 0x09),          # Alt + Tab
    "switch_window": (0x12, 0x09),    # Alt + Tab
    "minimize_all": (0x5B, 0x4D),     # Win + M
    "screenshot_snip": (0x5B, 0x10, 0x53),  # Win + Shift + S
    "close_tab": (0x11, 0x57),        # Ctrl + W
    "new_tab": (0x11, 0x54),          # Ctrl + T
    "next_tab": (0x11, 0x09),         # Ctrl + Tab
    "fullscreen": (0x7A,),            # F11
}

KEYEVENTF_KEYUP = 0x0002


def run_safe_shortcut(name: str) -> dict[str, Any]:
    key = (name or "").strip().lower()
    combo = SAFE_SHORTCUTS.get(key)
    if combo is None:
        raise AppControlError(
            ErrorCode.ACTION_NOT_ALLOWED,
            f"Atalho '{name}' não permitido. Opções: {', '.join(sorted(SAFE_SHORTCUTS.keys()))}.",
        )
    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Atalhos disponíveis apenas no Windows.")

    user32 = ctypes.windll.user32
    for vk in combo:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.015)
    for vk in reversed(combo):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.01)

    return {"ok": True, "shortcut": key}


def get_clipboard_text(max_chars: int = 4000) -> dict[str, Any]:
    if win32clipboard is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Clipboard disponível apenas no Windows.")
    try:
        win32clipboard.OpenClipboard()
        try:
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return {"ok": True, "has_text": False, "text": ""}
            data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
        finally:
            win32clipboard.CloseClipboard()
        text = str(data)
        truncated = len(text) > max_chars
        return {"ok": True, "has_text": True, "text": text[:max_chars], "truncated": truncated}
    except Exception as exc:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, f"Falha ao ler clipboard: {exc}") from exc


def set_clipboard_text(text: str) -> dict[str, Any]:
    if win32clipboard is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Clipboard disponível apenas no Windows.")
    clean = str(text or "")[:10_000]
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(clean, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return {"ok": True, "length": len(clean)}
    except Exception as exc:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, f"Falha ao gravar clipboard: {exc}") from exc
