"""Configuração leve do PC Agent (config.agent.toml + .env + allowlist de programas)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from shared.runtime import get_app_base_dir

PROJECT_ROOT = get_app_base_dir(Path(__file__).resolve().parents[1])
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.agent.toml"


@dataclass(frozen=True)
class AllowedApp:
    """Definição de um programa autorizado na allowlist do PC Principal."""

    id: str
    name: str
    executable: str
    args: tuple[str, ...] = ()
    process_names: tuple[str, ...] = ()
    allow_close: bool = True
    close_requires_confirmation: bool = True

    def effective_process_names(self) -> tuple[str, ...]:
        if self.process_names:
            return tuple(p.lower() for p in self.process_names)
        return (Path(self.executable).name.lower(),)


DEFAULT_ALLOWED_APPS: tuple[AllowedApp, ...] = (
    AllowedApp(
        id="notepad",
        name="Bloco de Notas",
        executable="notepad.exe",
        process_names=("notepad.exe",),
        allow_close=True,
        close_requires_confirmation=True,
    ),
    AllowedApp(
        id="calculator",
        name="Calculadora",
        executable="calc.exe",
        process_names=("calculatorapp.exe", "calc.exe"),
        allow_close=True,
        close_requires_confirmation=False,
    ),
    AllowedApp(
        id="explorer",
        name="Explorador de Arquivos",
        executable="explorer.exe",
        process_names=("explorer.exe",),
        allow_close=False,  # Evita fechar o shell do Windows por acidente
        close_requires_confirmation=True,
    ),
    AllowedApp(
        id="edge",
        name="Microsoft Edge",
        executable="msedge.exe",
        process_names=("msedge.exe",),
        allow_close=True,
        close_requires_confirmation=True,
    ),
    AllowedApp(
        id="paint",
        name="Paint",
        executable="mspaint.exe",
        process_names=("mspaint.exe",),
        allow_close=True,
        close_requires_confirmation=True,
    ),
)


@dataclass(frozen=True)
class AgentConfig:
    """Configuração imutável do PC Agent."""

    host_url: str = "ws://127.0.0.1:8765/ws/agent"
    agent_id: str = "pc-principal"
    shared_token: str = ""
    tls_ca_cert_path: str = ""
    connect_timeout_seconds: float = 10.0
    auth_timeout_seconds: float = 10.0
    max_message_bytes: int = 65_536

    reconnect_initial_delay: float = 1.0
    reconnect_max_delay: float = 30.0
    reconnect_backoff_factor: float = 2.0
    reconnect_jitter_ratio: float = 0.2

    log_level: str = "INFO"
    log_dir: str = "pc_agent/logs"
    log_max_bytes: int = 2 * 1024 * 1024
    log_backup_count: int = 3

    allowed_apps: tuple[AllowedApp, ...] = field(default_factory=lambda: DEFAULT_ALLOWED_APPS)

    def resolve_path(self, relative_or_abs: str) -> Path:
        path = Path(relative_or_abs)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path


def _parse_allowed_apps(raw_allowlist: dict) -> tuple[AllowedApp, ...]:
    raw_apps = raw_allowlist.get("apps")
    if not isinstance(raw_apps, list) or not raw_apps:
        return DEFAULT_ALLOWED_APPS

    parsed: list[AllowedApp] = []
    for item in raw_apps:
        if not isinstance(item, dict):
            continue
        app_id = str(item.get("id", "")).strip().lower()
        name = str(item.get("name", app_id)).strip()
        executable = str(item.get("executable", "")).strip()
        if not app_id or not executable:
            continue
        raw_args = item.get("args", [])
        args = tuple(str(a) for a in raw_args) if isinstance(raw_args, list) else ()
        raw_procs = item.get("process_names", [])
        procs = tuple(str(p).strip().lower() for p in raw_procs if str(p).strip()) if isinstance(raw_procs, list) else ()
        parsed.append(
            AllowedApp(
                id=app_id,
                name=name or app_id,
                executable=executable,
                args=args,
                process_names=procs,
                allow_close=bool(item.get("allow_close", True)),
                close_requires_confirmation=bool(item.get("close_requires_confirmation", True)),
            )
        )

    return tuple(parsed) if parsed else DEFAULT_ALLOWED_APPS


def load_agent_config(
    config_path: Path | None = None,
    env_path: Path | None = None,
    require_token: bool = True,
) -> AgentConfig:
    """Carrega configuração do PC Agent via TOML e variáveis de ambiente."""
    load_dotenv(dotenv_path=env_path or (PROJECT_ROOT / ".env"), override=False)

    toml_path = config_path or Path(os.getenv("JARVIS_AGENT_CONFIG", str(DEFAULT_CONFIG_PATH)))
    raw: dict = {}
    if toml_path.exists():
        with toml_path.open("rb") as fh:
            raw = tomllib.load(fh)

    conn = raw.get("connection", {})
    reconn = raw.get("reconnect", {})
    logging_cfg = raw.get("logging", {})
    allowlist_cfg = raw.get("allowlist", {})

    token = os.getenv("JARVIS_SHARED_TOKEN", "").strip()
    if require_token and (not token or token.startswith("TROQUE_ESTE_TOKEN")):
        raise RuntimeError(
            "JARVIS_SHARED_TOKEN não configurado ou inválido no .env do PC Agent. "
            "Use o mesmo token gerado no Notebook."
        )

    return AgentConfig(
        host_url=os.getenv("JARVIS_HOST_URL", str(conn.get("host_url", "ws://127.0.0.1:8765/ws/agent"))).strip(),
        agent_id=os.getenv("JARVIS_AGENT_ID", str(conn.get("agent_id", "pc-principal"))).strip(),
        shared_token=token,
        tls_ca_cert_path=os.getenv("JARVIS_TLS_CA_CERT_PATH", str(conn.get("tls_ca_cert_path", ""))).strip(),
        connect_timeout_seconds=float(conn.get("connect_timeout_seconds", 10.0)),
        auth_timeout_seconds=float(conn.get("auth_timeout_seconds", 10.0)),
        max_message_bytes=int(conn.get("max_message_bytes", 65_536)),
        reconnect_initial_delay=float(reconn.get("initial_delay_seconds", 1.0)),
        reconnect_max_delay=float(reconn.get("max_delay_seconds", 30.0)),
        reconnect_backoff_factor=float(reconn.get("backoff_factor", 2.0)),
        reconnect_jitter_ratio=float(reconn.get("jitter_ratio", 0.2)),
        log_level=os.getenv("JARVIS_AGENT_LOG_LEVEL", str(logging_cfg.get("level", "INFO"))).upper(),
        log_dir=str(logging_cfg.get("log_dir", "pc_agent/logs")),
        log_max_bytes=int(logging_cfg.get("max_bytes", 2 * 1024 * 1024)),
        log_backup_count=int(logging_cfg.get("backup_count", 3)),
        allowed_apps=_parse_allowed_apps(allowlist_cfg),
    )
