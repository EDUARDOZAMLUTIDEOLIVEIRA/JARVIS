"""Ponto de entrada do JARVIS Host (Notebook) — compatível com Python e JARVIS-Host.exe.

Ao iniciar normalmente, sobe o servidor FastAPI e abre a interface J.A.R.V.I.S.
em modo janela de aplicativo (Edge/Chrome --app), sem barras de navegador.
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import uvicorn

from host.core.config import PROJECT_ROOT, HostConfig, load_host_config
from host.core.logging_setup import configure_host_logging
from host.network.server import create_app
from shared.protocol import PROTOCOL_VERSION
from shared.runtime import detect_lan_ipv4s, pause_on_exit_if_interactive, write_env_values
from shared.security import generate_token


def _run_first_time_setup(env_path) -> None:
    print("=" * 64)
    print("  JARVIS HOST — CONFIGURACAO INICIAL (NOTEBOOK)")
    print("=" * 64)
    print("\nNenhum arquivo .env configurado foi encontrado nesta pasta.")
    token = generate_token(32)
    write_env_values(
        env_path,
        {
            "JARVIS_SHARED_TOKEN": token,
            "JARVIS_AGENT_ID": "pc-principal",
        },
    )
    print(f"\n[OK] Token de seguranca (256 bits) gerado e salvo em:\n     {env_path}")
    print("\nCopie este token para usar no JARVIS-PCAgent.exe no PC Principal:")
    print(f"\n  {token}\n")
    ips = detect_lan_ipv4s()
    if ips:
        print("IPs da rede local detectados neste Notebook:")
        for ip in ips:
            print(f"  - ws://{ip}:8765/ws/agent")
    else:
        print("Nao foi possivel detectar IP de LAN automaticamente. Confira com 'ipconfig'.")
    print("=" * 64 + "\n")


def _print_startup_banner(config: HostConfig) -> None:
    ips = detect_lan_ipv4s()
    ws_scheme = "wss" if config.tls_enabled else "ws"
    http_scheme = "https" if config.tls_enabled else "http"
    print("=" * 64)
    print(f"  JARVIS HOST — SERVIDOR + INTERFACE (Protocolo v{PROTOCOL_VERSION})")
    print("=" * 64)
    print(f"  Interface    : {http_scheme}://127.0.0.1:{config.port}/")
    print(f"  Escutando em : {config.bind_host}:{config.port} (TLS={'ativo' if config.tls_enabled else 'desativado'})")
    print(f"  Pasta base   : {PROJECT_ROOT}")
    print(f"  Agentes ok   : {', '.join(config.allowed_agent_ids)}")
    if ips:
        print("  Enderecos LAN para o PC Principal:")
        for ip in ips:
            print(f"    -> {ws_scheme}://{ip}:{config.port}/ws/agent")
    print("  Pressione Ctrl+C para encerrar com seguranca.")
    print("=" * 64)


def _find_chromium_app_binary() -> str | None:
    """Encontra Edge (nativo no Windows 11) ou Chrome para abrir como janela de app."""
    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    from pathlib import Path

    for item in candidates:
        if item and Path(item).exists():
            return item
    return None


def _wait_and_launch_ui(url: str, port: int) -> None:
    """Aguarda o servidor subir e abre a janela dedicada J.A.R.V.I.S."""
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                break
        except OSError:
            time.sleep(0.15)
    else:
        return

    browser_bin = _find_chromium_app_binary()
    if browser_bin:
        try:
            subprocess.Popen(
                [
                    browser_bin,
                    f"--app={url}",
                    "--window-size=1180,760",
                    "--disable-extensions",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass

    webbrowser.open(url, new=1)


def _load_or_setup_config(interactive: bool) -> HostConfig:
    env_path = PROJECT_ROOT / ".env"
    try:
        return load_host_config(require_token=True)
    except RuntimeError:
        if not interactive or sys.stdin is None or not sys.stdin.isatty():
            raise
        _run_first_time_setup(env_path)
        return load_host_config(require_token=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS Host (Notebook).")
    parser.add_argument("--version", action="store_true", help="Exibe a versao do protocolo e sai.")
    parser.add_argument("--check", action="store_true", help="Valida configuracao e interface sem iniciar o servidor.")
    parser.add_argument("--show-token", action="store_true", help="Mostra o token atual do .env (para configurar o PC Principal).")
    parser.add_argument("--no-ui", action="store_true", help="Inicia apenas o servidor, sem abrir a janela visual.")
    parser.add_argument("--no-pause", action="store_true", help="Nao pausa ao encerrar com erro.")
    args = parser.parse_args(argv)

    if args.version:
        print(f"JARVIS Host (protocolo v{PROTOCOL_VERSION})")
        return 0

    try:
        config = _load_or_setup_config(interactive=not args.check and not args.no_pause)

        if args.show_token:
            print(config.shared_token)
            return 0

        if args.check:
            _ = create_app(config)
            from host.network.server import _resolve_interface_dir

            ui_ok = (_resolve_interface_dir() / "index.html").exists()
            print(f"CHECK_OK host protocol={PROTOCOL_VERSION} port={config.port} ui={ui_ok} base_dir={PROJECT_ROOT}")
            return 0

        logger = configure_host_logging(
            level=config.log_level,
            log_dir=config.resolve_path(config.log_dir),
            max_bytes=config.log_max_bytes,
            backup_count=config.log_backup_count,
        )

        ssl_certfile: str | None = None
        ssl_keyfile: str | None = None
        if config.tls_enabled:
            cert = config.resolve_path(config.tls_cert_path)
            key = config.resolve_path(config.tls_key_path)
            if not cert.exists() or not key.exists():
                raise FileNotFoundError(
                    f"TLS habilitado, mas certificado/chave nao encontrados: {cert} / {key}. "
                    "Gere com: python scripts/generate_cert.py"
                )
            ssl_certfile = str(cert)
            ssl_keyfile = str(key)

        app = create_app(config)
        _print_startup_banner(config)

        if not args.no_ui:
            scheme = "https" if config.tls_enabled else "http"
            ui_url = f"{scheme}://127.0.0.1:{config.port}/"
            threading.Thread(
                target=_wait_and_launch_ui,
                args=(ui_url, config.port),
                daemon=True,
                name="jarvis-ui-launcher",
            ).start()

        logger.info(
            "Iniciando uvicorn em %s:%d (API localhost_only=%s, UI=%s).",
            config.bind_host,
            config.port,
            config.api_localhost_only,
            not args.no_ui,
        )
        uvicorn.run(
            app,
            host=config.bind_host,
            port=config.port,
            ssl_certfile=ssl_certfile,
            ssl_keyfile=ssl_keyfile,
            log_level=config.log_level.lower(),
            ws_max_size=config.max_message_bytes,
        )
        return 0
    except KeyboardInterrupt:
        print("\nJARVIS Host encerrado pelo usuario.")
        return 0
    except Exception as exc:
        print(f"\n[ERRO] Falha ao iniciar JARVIS Host: {exc}", file=sys.stderr)
        if not args.no_pause:
            pause_on_exit_if_interactive()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
