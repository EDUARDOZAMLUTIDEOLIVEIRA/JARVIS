"""Ações de mídia, volume, navegador, pastas e energia para o PC Principal (Windows 11).

- Mídia e volume relativo/mudo via API nativa Win32 (keybd_event) — zero peso extra.
- Navegador abre apenas URLs http/https validadas (bloqueia file://, javascript:, etc.).
- Energia (suspender, reiniciar, desligar) exige confirmação explícita (confirmed=true).
- Nenhuma execução arbitrária de shell/PowerShell.
"""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pc_agent.actions.apps import AppControlError
from shared.protocol import ErrorCode

# Virtual-Key codes oficiais do Windows
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3

KEYEVENTF_KEYUP = 0x0002

MEDIA_KEY_MAP: dict[str, int] = {
    "play_pause": VK_MEDIA_PLAY_PAUSE,
    "next": VK_MEDIA_NEXT_TRACK,
    "previous": VK_MEDIA_PREV_TRACK,
    "prev": VK_MEDIA_PREV_TRACK,
    "stop": VK_MEDIA_STOP,
    "mute": VK_VOLUME_MUTE,
    "volume_up": VK_VOLUME_UP,
    "volume_down": VK_VOLUME_DOWN,
}

POWER_ACTIONS = {"lock", "sleep", "restart", "shutdown", "cancel_shutdown"}


def _tap_vk(vk_code: int, times: int = 1) -> None:
    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Controle de mídia disponível apenas no Windows.")
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
        if times > 1:
            time.sleep(0.025)


def control_media(action: str, steps: int = 1) -> dict[str, Any]:
    """Executa comandos de mídia ou volume no PC Principal."""
    op = (action or "").strip().lower()
    vk = MEDIA_KEY_MAP.get(op)
    if vk is None:
        raise AppControlError(
            ErrorCode.INVALID_PARAMS,
            f"Ação de mídia inválida: '{action}'. Use: {', '.join(sorted(MEDIA_KEY_MAP.keys()))}.",
        )

    safe_steps = max(1, min(int(steps), 25)) if op in {"volume_up", "volume_down"} else 1
    _tap_vk(vk, times=safe_steps)
    return {
        "ok": True,
        "action": op,
        "steps": safe_steps,
    }


def validate_web_url(raw_url: str) -> str:
    """Valida URL garantindo apenas esquemas seguros http:// ou https://."""
    url = (raw_url or "").strip()
    if not url:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "URL vazia.")
    if "://" not in url:
        url = "https://" + url

    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise AppControlError(
            ErrorCode.ACTION_NOT_ALLOWED,
            f"Esquema de URL bloqueado por segurança: '{parsed.scheme}'. Apenas http/https são permitidos.",
        )
    if not parsed.netloc or "." not in parsed.netloc and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise AppControlError(ErrorCode.INVALID_PARAMS, f"Endereço web inválido: '{raw_url}'.")
    return url


def _find_windows_browser() -> str | None:
    import shutil

    for cand in (
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if cand and Path(cand).exists():
            return cand
    return None


def open_web_url(raw_url: str, background: bool = False) -> dict[str, Any]:
    """Abre um site (Google, YouTube, Netflix, etc.) no navegador do PC.

    Quando `background=True`, tenta abrir minimizado sem roubar foco da tela/jogo.
    """
    from pc_agent.actions.apps import make_background_startupinfo

    url = validate_web_url(raw_url)
    if background and platform.system() == "Windows":
        browser_bin = _find_windows_browser()
        if browser_bin:
            subprocess.Popen(
                [browser_bin, url],
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                startupinfo=make_background_startupinfo(background=True),
            )
            return {"ok": True, "opened": True, "url": url, "background": True}

    opened = webbrowser.open(url, new=2)
    return {
        "ok": True,
        "opened": bool(opened),
        "url": url,
        "background": False,
    }


def _keep_spotify_in_background(prev_hwnd: int | None, wait_seconds: float = 2.0) -> None:
    """Se o Spotify roubar o foco ao abrir/executar URI, minimiza e devolve o foco ao usuário."""
    if platform.system() != "Windows":
        return
    try:
        import psutil
        import win32con
        import win32gui
        import win32process
    except ImportError:
        return

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        def _hide_cb(hwnd: int, _extra: Any) -> bool:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if psutil.Process(pid).name().lower() == "spotify.exe":
                    win32gui.ShowWindow(hwnd, win32con.SW_SHOWMINNOACTIVE)
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_hide_cb, None)
            if prev_hwnd and win32gui.IsWindow(prev_hwnd):
                fg = win32gui.GetForegroundWindow()
                if fg != prev_hwnd:
                    try:
                        _, fg_pid = win32process.GetWindowThreadProcessId(fg)
                        if psutil.Process(fg_pid).name().lower() == "spotify.exe":
                            win32gui.SetForegroundWindow(prev_hwnd)
                    except Exception:
                        pass
        except Exception:
            pass
        time.sleep(0.25)


def open_spotify(kind: str = "home", query: str = "", background: bool = True) -> dict[str, Any]:
    """Abre o Spotify Desktop via URI oficial `spotify:` (fallback seguro para Spotify Web).

    Por padrão (`background=True`), abre minimizado e garante que não roube o foco da tela/jogo.
    """
    from urllib.parse import quote

    from pc_agent.actions.apps import make_background_startupinfo

    mode = (kind or "home").strip().lower()
    clean_q = (query or "").strip()

    if mode == "search" and clean_q:
        uri = f"spotify:search:{quote(clean_q)}"
        fallback_url = f"https://open.spotify.com/search/{quote(clean_q)}"
    elif mode == "playlist" or mode == "collection":
        uri = "spotify:collection:tracks"
        fallback_url = "https://open.spotify.com/collection/tracks"
    else:
        uri = "spotify:"
        fallback_url = "https://open.spotify.com"

    if platform.system() == "Windows":
        prev_hwnd = None
        if background:
            try:
                import win32gui

                prev_hwnd = win32gui.GetForegroundWindow()
            except Exception:
                prev_hwnd = None

        spotify_exe = Path(os.environ.get("APPDATA", "")) / r"Spotify\Spotify.exe"
        if background and spotify_exe.exists():
            try:
                subprocess.Popen(
                    [str(spotify_exe), "--minimized", f"--uri={uri}"],
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    startupinfo=make_background_startupinfo(background=True),
                )
                _keep_spotify_in_background(prev_hwnd, wait_seconds=1.5)
                return {"ok": True, "mode": "desktop", "uri": uri, "background": True, "fallback_url": fallback_url}
            except OSError:
                pass
        try:
            os.startfile(uri)  # noqa: S606 - URI fixa e validada (spotify:)
            if background:
                _keep_spotify_in_background(prev_hwnd, wait_seconds=2.0)
            return {"ok": True, "mode": "desktop", "uri": uri, "background": bool(background), "fallback_url": fallback_url}
        except OSError:
            pass

    res = open_web_url(fallback_url, background=background)
    return {"ok": res["ok"], "mode": "web", "uri": uri, "url": fallback_url, "background": res["background"]}


def _known_folders() -> dict[str, Path]:
    home = Path.home()
    return {
        "home": home,
        "desktop": home / "Desktop",
        "downloads": home / "Downloads",
        "documents": home / "Documents",
        "documentos": home / "Documents",
        "music": home / "Music",
        "musicas": home / "Music",
        "videos": home / "Videos",
        "pictures": home / "Pictures",
        "imagens": home / "Pictures",
    }


def open_known_folder(folder_key: str, extra_folders: dict[str, str] | None = None) -> dict[str, Any]:
    """Abre apenas pastas conhecidas do usuário ou explicitamente cadastradas."""
    key = (folder_key or "").strip().lower()
    mapping = _known_folders()
    if extra_folders:
        for k, v in extra_folders.items():
            mapping[str(k).strip().lower()] = Path(v)

    target = mapping.get(key)
    if target is None:
        raise AppControlError(
            ErrorCode.ACTION_NOT_ALLOWED,
            f"Pasta '{folder_key}' não está na lista autorizada. Opções: {', '.join(sorted(mapping.keys()))}.",
        )
    if not target.exists() or not target.is_dir():
        raise AppControlError(ErrorCode.APP_NOT_FOUND, f"Pasta não encontrada: {target}")

    if platform.system() == "Windows":
        os.startfile(str(target))  # noqa: S606 - caminho validado pela allowlist
    else:  # pragma: no cover
        subprocess.Popen(["xdg-open", str(target)], shell=False)

    return {
        "ok": True,
        "folder": key,
        "path": str(target),
    }


def control_power(action: str, confirmed: bool = False, delay_seconds: int = 15) -> dict[str, Any]:
    """Executa ações de energia do Windows com confirmação explícita para operações críticas."""
    op = (action or "").strip().lower()
    if op not in POWER_ACTIONS:
        raise AppControlError(
            ErrorCode.INVALID_PARAMS,
            f"Ação de energia inválida: '{action}'. Use: {', '.join(sorted(POWER_ACTIONS))}.",
        )

    if op in {"sleep", "restart", "shutdown"} and not confirmed:
        labels = {
            "sleep": "suspender o PC Principal",
            "restart": "reiniciar o PC Principal",
            "shutdown": "desligar o PC Principal",
        }
        raise AppControlError(
            ErrorCode.CONFIRMATION_REQUIRED,
            f"Confirmação explícita necessária para {labels[op]}. Autorize na interface ou envie confirmed=true.",
        )

    if platform.system() != "Windows":
        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Ações de energia disponíveis apenas no Windows.")

    safe_delay = max(5, min(int(delay_seconds), 300))

    if op == "lock":
        ctypes.windll.user32.LockWorkStation()
        return {"ok": True, "action": "lock", "executed": True}

    if op == "sleep":
        subprocess.Popen(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"ok": True, "action": "sleep", "executed": True}

    if op == "restart":
        subprocess.Popen(
            ["shutdown.exe", "/r", "/t", str(safe_delay), "/c", "JARVIS: reinicializacao autorizada pelo usuario."],
            shell=False,
        )
        return {"ok": True, "action": "restart", "delay_seconds": safe_delay, "cancellable": True}

    if op == "shutdown":
        subprocess.Popen(
            ["shutdown.exe", "/s", "/t", str(safe_delay), "/c", "JARVIS: desligamento autorizado pelo usuario."],
            shell=False,
        )
        return {"ok": True, "action": "shutdown", "delay_seconds": safe_delay, "cancellable": True}

    # cancel_shutdown
    subprocess.Popen(["shutdown.exe", "/a"], shell=False)
    return {"ok": True, "action": "cancel_shutdown", "executed": True}
