"""Controle seguro do Discord Desktop no PC Principal (Windows 11).

Sem self-bot e sem uso de token de usuário (100% compatível com os Termos do Discord):
- `open`       : Abre ou foca o Discord Desktop (`discord://`).
- `mute`       : Alterna mutar/desmutar microfone (Ctrl+Shift+M in-app ou `DISCORD_MUTE_KEY` global).
- `deafen`     : Alterna ensurdecer/dessensurdecer (Ctrl+Shift+D in-app ou `DISCORD_DEAFEN_KEY` global).
- `disconnect` : Desconecta da call usando `DISCORD_DISCONNECT_KEY` global (se configurada)
                 ou instrução rápida de 10 segundos caso ainda não vinculada.
- `join`       : Entra em um canal de voz por ID/URL oficial (`discord://discord.com/channels/...`),
                 apelido em `DISCORD_CHANNELS`, ou via Quick Switcher (`Ctrl+K` + `!nome`).
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import time
from typing import Any

from pc_agent.actions.apps import AppControlError
from shared.protocol import ErrorCode

if platform.system() == "Windows":
    import win32api
    import win32clipboard
    import win32con
    import win32gui
    import win32process
else:  # pragma: no cover
    win32api = None
    win32clipboard = None
    win32con = None
    win32gui = None
    win32process = None

KEYEVENTF_KEYUP = 0x0002

_VK_MAP: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pgdn": 0x22,
}
for _ch in "abcdefghijklmnopqrstuvwxyz0123456789":
    _VK_MAP[_ch] = ord(_ch.upper())
for _fn in range(1, 25):
    _VK_MAP[f"f{_fn}"] = 0x6F + _fn

_CHANNEL_URL_RE = re.compile(
    r"^(?:https?://(?:ptb\.|canary\.)?discord(?:app)?\.com|discord://discord\.com)/channels/(\d{15,22})/(\d{15,22})(?:/\d+)?$",
    re.IGNORECASE,
)
_CHANNEL_PAIR_RE = re.compile(r"^(\d{15,22})/(\d{15,22})$")
_SAFE_QUERY_RE = re.compile(r"[^a-zA-Z0-9À-ÿ\s\-_]")


def _parse_hotkey(spec: str) -> tuple[int, ...] | None:
    raw = (spec or "").strip().lower()
    if not raw:
        return None
    parts = [p.strip() for p in re.split(r"[+\s]+", raw) if p.strip()]
    if not parts:
        return None
    vks: list[int] = []
    for part in parts:
        vk = _VK_MAP.get(part)
        if vk is None:
            return None
        vks.append(vk)
    return tuple(vks)


def _send_vk_combo(combo: tuple[int, ...]) -> None:
    user32 = ctypes.windll.user32
    for vk in combo:
        scan = user32.MapVirtualKeyW(vk, 0)
        user32.keybd_event(vk, scan, 0, 0)
        time.sleep(0.025)
    # Segura a combinação completa por ~80ms para hooks globais do Electron/Discord reconhecerem
    time.sleep(0.08)
    for vk in reversed(combo):
        scan = user32.MapVirtualKeyW(vk, 0)
        user32.keybd_event(vk, scan, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


def _find_discord_hwnd() -> int | None:
    if win32gui is None or win32process is None:
        return None
    try:
        import psutil
    except ImportError:
        return None

    found: list[tuple[int, int]] = []

    def _callback(hwnd: int, _extra: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            proc_name = psutil.Process(pid).name().lower()
            if proc_name == "discord.exe" or "discord" in proc_name:
                # Prioriza a janela principal (maior área/título com "Discord")
                score = 2 if "discord" in title.lower() else 1
                found.append((score, hwnd))
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_callback, None)
    if not found:
        return None
    found.sort(key=lambda item: item[0], reverse=True)
    return found[0][1]


def _focus_hwnd_safely(hwnd: int) -> bool:
    if win32gui is None or win32con is None or win32process is None or win32api is None:
        return False
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.08)
        fg_hwnd = win32gui.GetForegroundWindow()
        if fg_hwnd == hwnd:
            return True
        user32 = ctypes.windll.user32
        cur_tid = win32api.GetCurrentThreadId()
        fg_tid = win32process.GetWindowThreadProcessId(fg_hwnd)[0] if fg_hwnd else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
        try:
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(fg_tid, cur_tid, False)
        time.sleep(0.12)
        return True
    except Exception:
        return False


def _restore_hwnd(hwnd: int | None) -> None:
    if not hwnd or win32gui is None:
        return
    try:
        if win32gui.IsWindow(hwnd):
            win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _paste_text_preserving_clipboard(text: str) -> None:
    if win32clipboard is None or win32con is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Clipboard indisponível neste sistema.")
    old_text: str | None = None
    try:
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                old_text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        old_text = None

    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()

        time.sleep(0.04)
        _send_vk_combo((0x11, 0x56))  # Ctrl+V
        time.sleep(0.08)
    finally:
        if old_text is not None:
            try:
                win32clipboard.OpenClipboard()
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardText(old_text, win32con.CF_UNICODETEXT)
                finally:
                    win32clipboard.CloseClipboard()
            except Exception:
                pass


def _load_saved_channels() -> dict[str, str]:
    """Lê `DISCORD_CHANNELS=geral=123/456,mine=789/012` do ambiente."""
    raw = os.getenv("DISCORD_CHANNELS", "").strip()
    mapping: dict[str, str] = {}
    if not raw:
        return mapping
    for item in raw.split(","):
        if "=" not in item:
            continue
        name, target = item.split("=", 1)
        clean_name = _SAFE_QUERY_RE.sub("", name).strip().lower()
        clean_target = target.strip()
        if clean_name and (_CHANNEL_PAIR_RE.match(clean_target) or _CHANNEL_URL_RE.match(clean_target)):
            mapping[clean_name] = clean_target
    return mapping


def _to_discord_uri(value: str) -> str | None:
    raw = (value or "").strip()
    m_pair = _CHANNEL_PAIR_RE.match(raw)
    if m_pair:
        return f"discord://discord.com/channels/{m_pair.group(1)}/{m_pair.group(2)}"
    m_url = _CHANNEL_URL_RE.match(raw)
    if m_url:
        return f"discord://discord.com/channels/{m_url.group(1)}/{m_url.group(2)}"
    return None


def _ensure_discord_open(wait_seconds: float = 0.0) -> int | None:
    hwnd = _find_discord_hwnd()
    if hwnd is not None:
        return hwnd
    if platform.system() != "Windows":
        return None
    try:
        os.startfile("discord://")  # type: ignore[attr-defined]
    except OSError:
        return None
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while time.monotonic() < deadline:
        time.sleep(0.4)
        hwnd = _find_discord_hwnd()
        if hwnd is not None:
            return hwnd
    return _find_discord_hwnd()


def _run_in_app_hotkey(combo: tuple[int, ...], background: bool = True) -> bool:
    hwnd = _find_discord_hwnd()
    if hwnd is None:
        return False
    prev_hwnd = win32gui.GetForegroundWindow() if win32gui is not None else None
    focused = _focus_hwnd_safely(hwnd)
    if not focused:
        return False
    _send_vk_combo(combo)
    time.sleep(0.06)
    if background and prev_hwnd and prev_hwnd != hwnd:
        _restore_hwnd(prev_hwnd)
    return True


def control_discord(
    action: str,
    query: str = "",
    channel_url: str = "",
    background: bool = True,
) -> dict[str, Any]:
    """Executa ação segura no Discord Desktop do PC Principal."""
    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Controle do Discord disponível apenas no Windows.")

    act = (action or "").strip().lower()
    if act not in {"open", "mute", "toggle_mute", "deafen", "toggle_deafen", "disconnect", "leave", "join"}:
        raise AppControlError(
            ErrorCode.ACTION_NOT_ALLOWED,
            f"Ação Discord inválida: '{action}'. Opções: open, mute, deafen, disconnect, join.",
        )

    if act == "open":
        hwnd = _ensure_discord_open(wait_seconds=0.5)
        if hwnd is not None and not background:
            _focus_hwnd_safely(hwnd)
        return {"ok": True, "action": "open", "running": hwnd is not None}

    if act in {"mute", "toggle_mute"}:
        raw_mute = os.getenv("DISCORD_MUTE_KEY", "ctrl+alt+shift+d").strip()
        custom = _parse_hotkey(raw_mute)
        if custom is not None:
            _send_vk_combo(custom)
            return {"ok": True, "action": "mute", "mode": "global_hotkey", "hotkey": raw_mute}
        hwnd = _find_discord_hwnd()
        if hwnd is None:
            raise AppControlError(ErrorCode.EXECUTION_ERROR, "Discord não está aberto no PC Principal.")
        ok = _run_in_app_hotkey((0x11, 0x10, 0x4D), background=background)  # Ctrl+Shift+M
        if not ok:
            raise AppControlError(ErrorCode.EXECUTION_ERROR, "Não foi possível enviar o atalho de mudo ao Discord.")
        return {"ok": True, "action": "mute", "mode": "in_app_hotkey"}

    if act in {"deafen", "toggle_deafen"}:
        raw_deafen = os.getenv("DISCORD_DEAFEN_KEY", "ctrl+alt+s").strip()
        custom = _parse_hotkey(raw_deafen)
        if custom is not None:
            _send_vk_combo(custom)
            return {"ok": True, "action": "deafen", "mode": "global_hotkey", "hotkey": raw_deafen}
        hwnd = _find_discord_hwnd()
        if hwnd is None:
            raise AppControlError(ErrorCode.EXECUTION_ERROR, "Discord não está aberto no PC Principal.")
        ok = _run_in_app_hotkey((0x11, 0x10, 0x44), background=background)  # Ctrl+Shift+D
        if not ok:
            raise AppControlError(ErrorCode.EXECUTION_ERROR, "Não foi possível enviar o atalho de ensurdecer ao Discord.")
        return {"ok": True, "action": "deafen", "mode": "in_app_hotkey"}

    if act in {"disconnect", "leave"}:
        raw_key = os.getenv("DISCORD_DISCONNECT_KEY", "").strip()
        custom = _parse_hotkey(raw_key)
        if custom is not None:
            # Tenta global primeiro; se a janela do Discord estiver aberta, envia também com foco rápido
            _send_vk_combo(custom)
            return {"ok": True, "action": "disconnect", "mode": "global_hotkey", "hotkey": raw_key}
        return {
            "ok": False,
            "action": "disconnect",
            "needs_hotkey_setup": True,
            "hotkey_configured": False,
            "message": (
                "O Discord não tem atalho padrão para desconectar. "
                "No Discord, vá em Configurações → Atalhos de teclado → adicione 'Desconectar' "
                "(ex: Ctrl+Alt+Shift+D) e coloque DISCORD_DISCONNECT_KEY=ctrl+alt+shift+d no .env do PC Principal."
            ),
        }

    # act == "join"
    direct_uri = _to_discord_uri(channel_url)
    clean_query = _SAFE_QUERY_RE.sub("", query or "").strip()[:60]
    if not direct_uri and clean_query:
        saved = _load_saved_channels()
        q_low = clean_query.lower()
        if q_low in saved:
            direct_uri = _to_discord_uri(saved[q_low])
        else:
            for alias, target in saved.items():
                if q_low in alias or alias in q_low:
                    direct_uri = _to_discord_uri(target)
                    break

    if direct_uri:
        try:
            os.startfile(direct_uri)  # type: ignore[attr-defined]
        except OSError as exc:
            raise AppControlError(ErrorCode.EXECUTION_ERROR, f"Falha ao abrir link do Discord: {exc}") from exc
        return {"ok": True, "action": "join", "mode": "uri", "target": direct_uri}

    if not clean_query:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "Informe o nome ou link do canal de voz do Discord.")

    hwnd = _ensure_discord_open(wait_seconds=6.0)
    if hwnd is None:
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Discord não encontrado ou ainda carregando no PC Principal.")

    prev_hwnd = win32gui.GetForegroundWindow() if win32gui is not None else None
    if not _focus_hwnd_safely(hwnd):
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Não foi possível focar a janela do Discord.")

    # Quick Switcher (Ctrl+K) com prefixo '!' filtra especificamente CANAIS DE VOZ no Discord
    _send_vk_combo((0x11, 0x4B))  # Ctrl+K
    time.sleep(0.28)
    _paste_text_preserving_clipboard(f"!{clean_query}")
    time.sleep(0.45)
    _send_vk_combo((0x0D,))  # Enter
    time.sleep(0.12)
    if background and prev_hwnd and prev_hwnd != hwnd:
        _restore_hwnd(prev_hwnd)

    return {"ok": True, "action": "join", "mode": "quick_switcher", "query": clean_query}
