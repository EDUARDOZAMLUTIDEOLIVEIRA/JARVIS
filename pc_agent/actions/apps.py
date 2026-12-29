"""Controle baseado em allowlist estrita para abrir e fechar programas autorizados."""

from __future__ import annotations

import difflib
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from pc_agent.config import AllowedApp
from shared.protocol import ErrorCode

SW_SHOWMINNOACTIVE = 7

# Executáveis bloqueados na abertura universal (evita abertura de shells/ferramentas destrutivas)
_BLOCKED_UNIVERSAL_NAMES = frozenset(
    {
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "regedit",
        "regedit.exe",
        "diskpart",
        "diskpart.exe",
        "format",
        "format.com",
        "wscript",
        "wscript.exe",
        "cscript",
        "cscript.exe",
        "mshta",
        "mshta.exe",
        "taskkill",
        "taskkill.exe",
        "rundll32",
        "rundll32.exe",
        "shutdown",
        "shutdown.exe",
    }
)


def make_background_startupinfo(background: bool = False) -> subprocess.STARTUPINFO | None:
    """Retorna STARTUPINFO para abrir janelas minimizadas sem roubar o foco no Windows."""
    if not background or platform.system() != "Windows":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = SW_SHOWMINNOACTIVE
    return si


class AppControlError(RuntimeError):
    """Erro controlado de allowlist/execução de programa autorizado."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def resolve_executable(executable: str) -> str | None:
    """Resolve caminho absoluto existente ou via PATH do Windows (sem shell=True)."""
    raw = executable.strip()
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_absolute():
        return str(candidate) if candidate.exists() else None
    found = shutil.which(raw)
    if found:
        return found
    # Fallback em System32 para apps nativos do Windows
    system_candidate = Path(r"C:\Windows\System32") / raw
    if system_candidate.exists():
        return str(system_candidate)
    return None


def find_running_pids(app: AllowedApp) -> list[int]:
    """Encontra PIDs em execução que correspondem aos nomes de processo da allowlist."""
    targets = set(app.effective_process_names())
    pids: list[int] = []
    for proc in psutil.process_iter(attrs=["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name in targets:
                pids.append(int(proc.info["pid"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return pids


class AppController:
    """Executa apenas ações sobre programas presentes na allowlist."""

    def __init__(self, allowed_apps: tuple[AllowedApp, ...]) -> None:
        self._apps: dict[str, AllowedApp] = {app.id.lower(): app for app in allowed_apps}

    def find_app_id_for_process(self, process_name: str) -> AllowedApp | None:
        target = (process_name or "").strip().lower()
        if not target:
            return None
        for app in self._apps.values():
            if target in app.effective_process_names():
                return app
        return None

    def get_app(self, app_id: str) -> AllowedApp:
        key = (app_id or "").strip().lower()
        app = self._apps.get(key)
        if app is None:
            raise AppControlError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Programa '{app_id}' não está na allowlist autorizada.",
            )
        return app

    def list_allowed(self) -> dict[str, Any]:
        result: list[dict[str, Any]] = []
        for app in self._apps.values():
            resolved = resolve_executable(app.executable)
            pids = find_running_pids(app)
            result.append(
                {
                    "id": app.id,
                    "name": app.name,
                    "executable": app.executable,
                    "available": resolved is not None,
                    "running": len(pids) > 0,
                    "running_count": len(pids),
                    "allow_close": app.allow_close,
                    "close_requires_confirmation": app.close_requires_confirmation,
                }
            )
        return {"apps": result, "count": len(result)}

    def open_app(self, app_id: str, background: bool = False) -> dict[str, Any]:
        app = self.get_app(app_id)
        resolved = resolve_executable(app.executable)
        if resolved is None:
            raise AppControlError(
                ErrorCode.APP_NOT_FOUND,
                f"Executável '{app.executable}' de '{app.name}' não foi encontrado neste PC.",
            )

        # Sem shell=True: previne injeção de comando; background=True usa SW_SHOWMINNOACTIVE
        startupinfo = make_background_startupinfo(background=background)
        proc = subprocess.Popen(
            [resolved, *app.args],
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            startupinfo=startupinfo,
        )
        return {
            "opened": True,
            "app_id": app.id,
            "name": app.name,
            "pid": proc.pid,
            "background": bool(background),
        }

    def restart_app(self, app_id: str, confirmed: bool = False, background: bool = False) -> dict[str, Any]:
        close_res = self.close_app(app_id=app_id, confirmed=confirmed, force=False)
        time.sleep(0.5)
        open_res = self.open_app(app_id=app_id, background=background)
        return {"restarted": True, "close": close_res, "open": open_res}

    @staticmethod
    def _safe_exists(path: Path) -> bool:
        try:
            return path.exists()
        except OSError:
            return False

    @classmethod
    def _clean_display_name(cls, name: str) -> str:
        return re.sub(r"[®™©]", "", (name or "")).strip()

    @classmethod
    def _scan_steam_games(cls) -> list[dict[str, str]]:
        """Lê jogos instalados do Steam via appmanifest_*.acf (somente leitura)."""
        games: list[dict[str, str]] = []
        steam_roots: list[Path] = []
        default_steam = Path(r"C:\Program Files (x86)\Steam")
        if cls._safe_exists(default_steam):
            steam_roots.append(default_steam)

        if platform.system() == "Windows":
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                    reg_path, _ = winreg.QueryValueEx(key, "SteamPath")
                    if reg_path:
                        p = Path(str(reg_path))
                        if cls._safe_exists(p) and p not in steam_roots:
                            steam_roots.append(p)
            except OSError:
                pass

        library_dirs: set[Path] = set()
        for root in steam_roots:
            sa = root / "steamapps"
            if cls._safe_exists(sa):
                library_dirs.add(sa)
            vdf = sa / "libraryfolders.vdf"
            if cls._safe_exists(vdf):
                try:
                    content = vdf.read_text(encoding="utf-8", errors="ignore")
                    for m in re.finditer(r'"path"\s+"([^"]+)"', content):
                        lib = Path(m.group(1).replace("\\\\", "\\")) / "steamapps"
                        if cls._safe_exists(lib):
                            library_dirs.add(lib)
                except OSError:
                    pass

        for sa in library_dirs:
            try:
                for acf in sa.glob("appmanifest_*.acf"):
                    try:
                        text = acf.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    id_m = re.search(r'"appid"\s+"(\d+)"', text)
                    name_m = re.search(r'"name"\s+"([^"]+)"', text)
                    if not id_m or not name_m:
                        continue
                    app_id = id_m.group(1)
                    name = cls._clean_display_name(name_m.group(1))
                    if not name or "redistributable" in name.lower() or "steamworks" in name.lower():
                        continue
                    games.append({"name": name, "source": "steam", "uri": f"steam://rungameid/{app_id}", "path": ""})
            except OSError:
                continue
        return games

    @classmethod
    def _scan_epic_games(cls) -> list[dict[str, str]]:
        """Lê jogos instalados da Epic Games Store via Manifests/*.item (somente leitura)."""
        games: list[dict[str, str]] = []
        manifest_dir = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Epic\EpicGamesLauncher\Data\Manifests"
        if not cls._safe_exists(manifest_dir):
            return games
        try:
            for item_file in manifest_dir.glob("*.item"):
                try:
                    data = json.loads(item_file.read_text(encoding="utf-8", errors="ignore"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(data, dict):
                    continue
                display = cls._clean_display_name(str(data.get("DisplayName", "")))
                ns = str(data.get("CatalogNamespace", "")).strip()
                item_id = str(data.get("CatalogItemId", "")).strip()
                app_name = str(data.get("AppName", "")).strip()
                if not display or not ns or not item_id or not app_name:
                    continue
                uri = f"com.epicgames.launcher://apps/{ns}%3A{item_id}%3A{app_name}?action=launch&silent=true"
                games.append({"name": display, "source": "epic", "uri": uri, "path": ""})
        except OSError:
            pass
        return games

    @staticmethod
    def _parse_url_shortcut(url_file: Path) -> str:
        """Extrai URL segura de um atalho .url (Steam/Epic/jogos/web)."""
        allowed_prefixes = (
            "steam://",
            "com.epicgames.launcher://",
            "uplay://",
            "battlenet://",
            "riotclient://",
            "xbox://",
            "ms-gamebar://",
            "https://",
            "http://",
        )
        try:
            text = url_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""
        m = re.search(r"^\s*URL\s*=\s*(.+?)\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
        if not m:
            return ""
        url = m.group(1).strip()
        if any(url.lower().startswith(pref) for pref in allowed_prefixes):
            return url
        return ""

    @classmethod
    def _collect_launch_entries(cls) -> tuple[list[dict[str, str]], list[str]]:
        """Coleta todos os aplicativos (Menu Iniciar + Área de Trabalho + OneDrive), launchers, Steam e Epic."""
        seen: set[str] = set()
        entries: list[dict[str, str]] = []

        shortcut_dirs = [
            ("start_menu", Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs"),
            ("start_menu", Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"),
            ("desktop", Path.home() / "Desktop"),
            ("desktop", Path.home() / "OneDrive" / "Desktop"),
            ("desktop", Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"),
        ]
        for source, base in shortcut_dirs:
            if not str(base) or not cls._safe_exists(base):
                continue
            try:
                for lnk in base.rglob("*.lnk"):
                    name = cls._clean_display_name(lnk.stem)
                    key = name.lower()
                    if not name or key in seen:
                        continue
                    if any(bad in key for bad in ("uninstall", "desinstalar", "readme", "ajuda", "help")):
                        continue
                    seen.add(key)
                    entries.append({"name": name, "source": source, "path": str(lnk), "uri": ""})
            except OSError:
                pass
            try:
                for url_file in base.rglob("*.url"):
                    name = cls._clean_display_name(url_file.stem)
                    key = name.lower()
                    if not name or key in seen:
                        continue
                    if any(bad in key for bad in ("uninstall", "desinstalar", "readme", "ajuda", "help")):
                        continue
                    target_uri = cls._parse_url_shortcut(url_file)
                    if not target_uri:
                        continue
                    seen.add(key)
                    entries.append({"name": name, "source": "shortcut_url", "path": "", "uri": target_uri})
            except OSError:
                pass

        known_launchers: dict[str, Path] = {
            "Steam": Path(r"C:\Program Files (x86)\Steam\steam.exe"),
            "Epic Games": Path(r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe"),
            "Riot Client": Path(r"C:\Riot Games\Riot Client\RiotClientServices.exe"),
            "Battle.net": Path(r"C:\Program Files (x86)\Battle.net\Battle.net Launcher.exe"),
            "OBS Studio": Path(r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"),
            "Spotify": Path(os.environ.get("APPDATA", "")) / r"Spotify\Spotify.exe",
            "Discord": Path(os.environ.get("LOCALAPPDATA", "")) / r"Discord\Update.exe",
            "VS Code": Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Microsoft VS Code\Code.exe",
            "Google Chrome": Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            "Microsoft Edge": Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        }
        detected_launchers: list[str] = []
        for lname, lpath in known_launchers.items():
            if cls._safe_exists(lpath):
                detected_launchers.append(lname)
                if lname.lower() not in seen:
                    seen.add(lname.lower())
                    entries.append({"name": lname, "source": "launcher", "path": str(lpath), "uri": ""})

        # Jogos Steam e Epic Games Store
        for game in cls._scan_steam_games():
            key = game["name"].lower()
            if key not in seen:
                seen.add(key)
                entries.append(game)
        for game in cls._scan_epic_games():
            key = game["name"].lower()
            if key not in seen:
                seen.add(key)
                entries.append(game)

        # Registro do Windows (Uninstall keys) — captura jogos/apps que não deixam atalho no Desktop
        for app in cls._scan_registry_uninstall_apps():
            key = app["name"].lower()
            if key not in seen:
                seen.add(key)
                entries.append(app)

        # Riot Games conhecidos (Valorant, League of Legends)
        for game in cls._scan_riot_games():
            key = game["name"].lower()
            if key not in seen:
                seen.add(key)
                entries.append(game)

        entries.sort(key=lambda item: item["name"].lower())
        return entries, detected_launchers

    @classmethod
    def _scan_riot_games(cls) -> list[dict[str, str]]:
        """Detecta Valorant / League of Legends via Riot Client (somente leitura)."""
        games: list[dict[str, str]] = []
        riot_exe = Path(r"C:\Riot Games\Riot Client\RiotClientServices.exe")
        if not cls._safe_exists(riot_exe):
            return games
        known = (
            ("Valorant", Path(r"C:\Riot Games\VALORANT\live\VALORANT.exe")),
            ("League of Legends", Path(r"C:\Riot Games\League of Legends\LeagueClient.exe")),
        )
        for name, exe_path in known:
            if cls._safe_exists(exe_path):
                games.append({"name": name, "source": "riot", "path": str(exe_path), "uri": ""})
        return games

    @classmethod
    def _scan_registry_uninstall_apps(cls) -> list[dict[str, str]]:
        """Lê DisplayName + executável no registro de desinstalação do Windows (somente leitura)."""
        if platform.system() != "Windows":
            return []
        import winreg

        apps: list[dict[str, str]] = []
        ignore_words = (
            "redistributable", "visual c++", ".net ", "sdk", "driver", "update",
            "uninstall", "desinstalar", "webview2", "runtime", "helper", "installer",
        )
        roots = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for hive, subkey in roots:
            try:
                with winreg.OpenKey(hive, subkey) as root_key:
                    count, _, _ = winreg.QueryInfoKey(root_key)
                    for i in range(count):
                        try:
                            name = winreg.EnumKey(root_key, i)
                            with winreg.OpenKey(root_key, name) as item_key:
                                display = ""
                                try:
                                    display = cls._clean_display_name(str(winreg.QueryValueEx(item_key, "DisplayName")[0]))
                                except OSError:
                                    continue
                                if not display or len(display) < 2:
                                    continue
                                disp_low = display.lower()
                                if any(w in disp_low for w in ignore_words):
                                    continue
                                exe_candidate = ""
                                try:
                                    icon_raw = str(winreg.QueryValueEx(item_key, "DisplayIcon")[0]).strip()
                                    # Remove índice de ícone (",0") e aspas
                                    icon_path = icon_raw.split(",", 1)[0].strip().strip('"')
                                    if icon_path.lower().endswith(".exe") and cls._safe_exists(Path(icon_path)):
                                        exe_candidate = icon_path
                                except OSError:
                                    pass
                                if not exe_candidate:
                                    continue
                                exe_name = Path(exe_candidate).name.lower()
                                if exe_name in _BLOCKED_UNIVERSAL_NAMES or any(b in exe_name for b in ("unins", "setup", "install")):
                                    continue
                                apps.append({"name": display, "source": "registry", "path": exe_candidate, "uri": ""})
                        except OSError:
                            continue
            except OSError:
                continue
        return apps

    @classmethod
    def discover_installed_apps(cls, query: str = "", limit: int = 100) -> dict[str, Any]:
        """Varredura somente-leitura do Menu Iniciar, Área de Trabalho, launchers e jogos Steam/Epic."""
        safe_q = (query or "").strip().lower()
        safe_limit = max(1, min(int(limit), 250))
        entries, detected_launchers = cls._collect_launch_entries()

        filtered = [e for e in entries if not safe_q or safe_q in e["name"].lower()]
        public_apps = [{"name": e["name"], "source": e["source"]} for e in filtered[:safe_limit]]
        detected_games = [e["name"] for e in entries if e["source"] in {"steam", "epic", "riot", "shortcut_url"}]
        return {
            "ok": True,
            "count": len(filtered),
            "launchers": detected_launchers,
            "games": detected_games[:80],
            "apps": public_apps,
        }

    def open_any_app(self, query: str, background: bool = True) -> dict[str, Any]:
        """Abre qualquer aplicativo ou jogo Steam descoberto no PC Principal."""
        raw_q = (query or "").strip()
        if not raw_q:
            raise AppControlError(ErrorCode.INVALID_PARAMS, "Parâmetro 'name' é obrigatório.")

        low_q = raw_q.lower()
        if low_q in _BLOCKED_UNIVERSAL_NAMES or f"{low_q}.exe" in _BLOCKED_UNIVERSAL_NAMES:
            raise AppControlError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Execução direta de '{raw_q}' bloqueada por segurança.",
            )

        # 1. Tenta primeiro na allowlist explícita (ex: "calculator", "notepad")
        if low_q in self._apps:
            return self.open_app(low_q, background=background)

        # 1.5. Apps Microsoft Store / URIs oficiais (ex: WhatsApp Desktop)
        if low_q in {"whatsapp", "whats app", "zap", "wpp"}:
            if platform.system() == "Windows":
                try:
                    os.startfile("whatsapp://")  # noqa: S606 - URI oficial do WhatsApp Desktop
                    return {"opened": True, "name": "WhatsApp", "source": "uri", "uri": "whatsapp://", "background": bool(background)}
                except OSError:
                    pass

        # 2. Aliases comuns PT-BR -> inglês
        alias_map = {
            "calculadora": "calculator",
            "bloco de notas": "notepad",
            "explorador": "explorer",
            "navegador": "edge",
            "vscode": "vs code",
            "visual studio code": "vs code",
            "chrome": "google chrome",
            "obs": "obs studio",
            "epic": "epic games",
        }
        search_q = alias_map.get(low_q, low_q)
        if search_q in self._apps:
            return self.open_app(search_q, background=background)

        # 3. Busca em todos os apps, launchers e jogos Steam descobertos
        entries, _ = self._collect_launch_entries()
        chosen: dict[str, str] | None = None

        # Exact match
        for e in entries:
            if e["name"].lower() == search_q:
                chosen = e
                break
        # Substring match
        if chosen is None:
            for e in entries:
                if search_q in e["name"].lower():
                    chosen = e
                    break
        # Fuzzy match (tolerante a sotaque/erros de STT em nomes em inglês, ex: "roquet lig" -> "Rocket League")
        if chosen is None and entries:
            q_tokens = set(re.findall(r"[a-z0-9]+", search_q))
            if q_tokens:
                best_score = 0.0
                best_entry: dict[str, str] | None = None
                for e in entries:
                    e_low = e["name"].lower()
                    e_tokens = set(re.findall(r"[a-z0-9]+", e_low))
                    if not e_tokens:
                        continue
                    overlap = len(q_tokens & e_tokens) / max(len(q_tokens), 1)
                    if overlap >= 0.75 and overlap > best_score:
                        best_score = overlap
                        best_entry = e
                if best_entry is not None:
                    chosen = best_entry

        if chosen is None and entries:
            names_low = [e["name"].lower() for e in entries]
            matches = difflib.get_close_matches(search_q, names_low, n=1, cutoff=0.58)
            if matches:
                idx = names_low.index(matches[0])
                chosen = entries[idx]

        if chosen is None:
            raise AppControlError(
                ErrorCode.APP_NOT_FOUND,
                f"Aplicativo ou jogo '{raw_q}' não foi encontrado neste PC.",
            )

        target_path = chosen.get("path", "")
        target_uri = chosen.get("uri", "")
        if target_path and Path(target_path).name.lower() in _BLOCKED_UNIVERSAL_NAMES:
            raise AppControlError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Aplicativo '{chosen['name']}' bloqueado por segurança.",
            )

        if target_uri:
            if platform.system() == "Windows":
                os.startfile(target_uri)  # noqa: S606 - URI steam://rungameid/<digits>
                return {"opened": True, "name": chosen["name"], "source": chosen["source"], "uri": target_uri, "background": False}
            raise AppControlError(ErrorCode.EXECUTION_ERROR, "Disponível apenas no Windows.")

        if not target_path or not self._safe_exists(Path(target_path)):
            raise AppControlError(ErrorCode.APP_NOT_FOUND, f"Atalho de '{chosen['name']}' não encontrado.")

        if platform.system() == "Windows":
            suffix = Path(target_path).suffix.lower()
            if suffix == ".exe":
                proc = subprocess.Popen(
                    [target_path],
                    shell=False,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    startupinfo=make_background_startupinfo(background=background),
                )
                return {
                    "opened": True,
                    "name": chosen["name"],
                    "source": chosen["source"],
                    "pid": proc.pid,
                    "background": bool(background),
                }
            # .lnk (Menu Iniciar / Desktop) — abre minimizado se background=True via show cmd
            os.startfile(target_path)  # noqa: S606 - atalho descoberto localmente
            return {
                "opened": True,
                "name": chosen["name"],
                "source": chosen["source"],
                "background": bool(background),
            }

        raise AppControlError(ErrorCode.EXECUTION_ERROR, "Abertura de aplicativos disponível apenas no Windows.")

    def close_app(self, app_id: str, confirmed: bool = False, force: bool = False) -> dict[str, Any]:
        app = self.get_app(app_id)
        if not app.allow_close:
            raise AppControlError(
                ErrorCode.ACTION_NOT_ALLOWED,
                f"Fechar '{app.name}' está bloqueado por segurança na allowlist.",
            )

        if app.close_requires_confirmation and not confirmed:
            raise AppControlError(
                ErrorCode.CONFIRMATION_REQUIRED,
                f"Confirmação explícita necessária para fechar '{app.name}'. Reenvie com confirmed=true.",
            )

        pids = find_running_pids(app)
        if not pids:
            return {
                "closed": False,
                "app_id": app.id,
                "name": app.name,
                "closed_count": 0,
                "message": f"'{app.name}' não está em execução.",
            }

        procs: list[psutil.Process] = []
        for pid in pids:
            try:
                p = psutil.Process(pid)
                p.terminate()
                procs.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        gone, alive = psutil.wait_procs(procs, timeout=3.0)
        killed_count = 0
        if alive and force:
            for p in alive:
                try:
                    p.kill()
                    killed_count += 1
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

        return {
            "closed": True,
            "app_id": app.id,
            "name": app.name,
            "terminated_count": len(gone),
            "killed_count": killed_count,
            "still_running_count": max(0, len(alive) - killed_count),
        }
