"""Carregamento de configuração do Host (config.host.toml + variáveis .env)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from shared.runtime import get_app_base_dir

PROJECT_ROOT = get_app_base_dir(Path(__file__).resolve().parents[2])
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.host.toml"


@dataclass(frozen=True)
class HostConfig:
    """Configuração imutável do servidor Host JARVIS."""

    bind_host: str = "0.0.0.0"
    port: int = 8765
    tls_enabled: bool = False
    tls_cert_path: str = "host/data/certs/host.crt"
    tls_key_path: str = "host/data/certs/host.key"

    shared_token: str = ""
    allowed_agent_ids: tuple[str, ...] = ("pc-principal",)
    allow_loopback: bool = True
    extra_allowed_cidrs: tuple[str, ...] = ()
    auth_max_clock_skew_seconds: int = 60
    auth_timeout_seconds: float = 10.0
    max_message_bytes: int = 65_536
    api_localhost_only: bool = True

    heartbeat_interval_seconds: float = 15.0
    heartbeat_timeout_seconds: float = 10.0

    log_level: str = "INFO"
    log_dir: str = "host/data/logs"
    log_max_bytes: int = 5 * 1024 * 1024
    log_backup_count: int = 5

    memory_db_path: str = "host/data/jarvis_memory.sqlite3"

    extra: dict = field(default_factory=dict)

    def resolve_path(self, relative_or_abs: str) -> Path:
        path = Path(relative_or_abs)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "sim", "on"}


def load_host_config(
    config_path: Path | None = None,
    env_path: Path | None = None,
    require_token: bool = True,
) -> HostConfig:
    """Carrega configuração do Host a partir de TOML e variáveis de ambiente."""
    load_dotenv(dotenv_path=env_path or (PROJECT_ROOT / ".env"), override=False)

    toml_path = config_path or Path(os.getenv("JARVIS_HOST_CONFIG", str(DEFAULT_CONFIG_PATH)))
    raw: dict = {}
    if toml_path.exists():
        with toml_path.open("rb") as fh:
            raw = tomllib.load(fh)

    server = raw.get("server", {})
    security = raw.get("security", {})
    heartbeat = raw.get("heartbeat", {})
    logging_cfg = raw.get("logging", {})

    token = os.getenv("JARVIS_SHARED_TOKEN", "").strip()
    if require_token and (not token or token.startswith("TROQUE_ESTE_TOKEN")):
        raise RuntimeError(
            "JARVIS_SHARED_TOKEN não configurado ou inválido. "
            "Execute 'python scripts/generate_token.py' para gerar um token seguro e defina-o no .env."
        )

    allowed_ids_env = os.getenv("JARVIS_ALLOWED_AGENT_IDS")
    if allowed_ids_env:
        allowed_ids = tuple(item.strip() for item in allowed_ids_env.split(",") if item.strip())
    else:
        allowed_ids = tuple(str(x).strip() for x in security.get("allowed_agent_ids", ["pc-principal"]) if str(x).strip())

    extra_cidrs = tuple(str(x).strip() for x in security.get("extra_allowed_cidrs", []) if str(x).strip())

    return HostConfig(
        bind_host=os.getenv("JARVIS_BIND_HOST", str(server.get("bind_host", "0.0.0.0"))),
        port=int(os.getenv("JARVIS_PORT", str(server.get("port", 8765)))),
        tls_enabled=_parse_bool(os.getenv("JARVIS_TLS_ENABLED"), bool(server.get("tls_enabled", False))),
        tls_cert_path=os.getenv("JARVIS_TLS_CERT_PATH", str(server.get("tls_cert_path", "host/data/certs/host.crt"))),
        tls_key_path=os.getenv("JARVIS_TLS_KEY_PATH", str(server.get("tls_key_path", "host/data/certs/host.key"))),
        shared_token=token,
        allowed_agent_ids=allowed_ids,
        allow_loopback=_parse_bool(os.getenv("JARVIS_ALLOW_LOOPBACK"), bool(security.get("allow_loopback", True))),
        extra_allowed_cidrs=extra_cidrs,
        auth_max_clock_skew_seconds=int(security.get("auth_max_clock_skew_seconds", 60)),
        auth_timeout_seconds=float(security.get("auth_timeout_seconds", 10.0)),
        max_message_bytes=int(security.get("max_message_bytes", 65_536)),
        api_localhost_only=_parse_bool(
            os.getenv("JARVIS_API_LOCALHOST_ONLY"),
            bool(security.get("api_localhost_only", True)),
        ),
        heartbeat_interval_seconds=float(heartbeat.get("interval_seconds", 15.0)),
        heartbeat_timeout_seconds=float(heartbeat.get("timeout_seconds", 10.0)),
        log_level=os.getenv("JARVIS_LOG_LEVEL", str(logging_cfg.get("level", "INFO"))).upper(),
        log_dir=str(logging_cfg.get("log_dir", "host/data/logs")),
        log_max_bytes=int(logging_cfg.get("max_bytes", 5 * 1024 * 1024)),
        log_backup_count=int(logging_cfg.get("backup_count", 5)),
        memory_db_path=os.getenv("JARVIS_MEMORY_DB_PATH", "host/data/jarvis_memory.sqlite3"),
    )
