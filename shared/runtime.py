"""Utilitários de ambiente de execução (compatível com código-fonte e PyInstaller .exe).

100% biblioteca padrão Python.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Retorna True quando executando como executável empacotado (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_app_base_dir(source_fallback: Path) -> Path:
    """Retorna o diretório base onde ficam .env, configs, logs e dados.

    Em modo .exe, usa a pasta ao lado do executável (e NÃO o diretório temporário _MEIPASS).
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return source_fallback.resolve()


def get_bundled_resource_dir(source_fallback: Path) -> Path:
    """Retorna o diretório de recursos estáticos embutidos no .exe (ex.: interface HTML/CSS/JS).

    Em modo PyInstaller --onefile, aponta para sys._MEIPASS; em código-fonte, usa source_fallback.
    """
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
    return source_fallback.resolve()


def detect_lan_ipv4s() -> list[str]:
    """Lista IPs IPv4 privados da rede local desta máquina."""
    found: set[str] = set()

    # Estratégia 1: resolução local do hostname
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            ip_str = info[4][0]
            try:
                ip = ipaddress.ip_address(ip_str)
            except ValueError:
                continue
            if ip.is_private and not ip.is_loopback and not ip.is_link_local:
                found.add(ip_str)
    except OSError:
        pass

    # Estratégia 2: rota UDP padrão (não envia pacotes pela rede)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip_str = sock.getsockname()[0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private and not ip.is_loopback:
                found.add(ip_str)
    except OSError:
        pass

    return sorted(found)


def write_env_values(env_path: Path, updates: dict[str, str]) -> None:
    """Cria ou atualiza chaves em um arquivo .env preservando as demais linhas."""
    lines: list[str] = []
    seen: set[str] = set()

    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            replaced = False
            for key, value in updates.items():
                if stripped.startswith(f"{key}="):
                    lines.append(f"{key}={value}")
                    seen.add(key)
                    replaced = True
                    break
            if not replaced:
                lines.append(line)

    for key, value in updates.items():
        if key not in seen:
            lines.append(f"{key}={value}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pause_on_exit_if_interactive(prompt: str = "\nPressione ENTER para fechar...") -> None:
    """Evita que a janela do .exe feche instantaneamente em caso de erro."""
    if is_frozen() and sys.stdin is not None and sys.stdin.isatty():
        try:
            input(prompt)
        except EOFError:
            pass
