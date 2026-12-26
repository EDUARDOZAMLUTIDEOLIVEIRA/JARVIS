"""Gera um token compartilhado forte (256 bits) e opcionalmente grava no .env."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from shared.security import generate_token


def write_token_to_env(env_path: Path, token: str, host_url: str | None = None, agent_id: str | None = None) -> None:
    lines: list[str] = []
    found_token = False
    found_url = False
    found_agent = False

    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("JARVIS_SHARED_TOKEN="):
                lines.append(f"JARVIS_SHARED_TOKEN={token}")
                found_token = True
            elif host_url and line.startswith("JARVIS_HOST_URL="):
                lines.append(f"JARVIS_HOST_URL={host_url}")
                found_url = True
            elif agent_id and line.startswith("JARVIS_AGENT_ID="):
                lines.append(f"JARVIS_AGENT_ID={agent_id}")
                found_agent = True
            else:
                lines.append(line)

    if not found_token:
        lines.append(f"JARVIS_SHARED_TOKEN={token}")
    if host_url and not found_url:
        lines.append(f"JARVIS_HOST_URL={host_url}")
    if agent_id and not found_agent:
        lines.append(f"JARVIS_AGENT_ID={agent_id}")

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera token criptográfico para o JARVIS.")
    parser.add_argument("--write-env", action="store_true", help="Salva o token diretamente no arquivo .env.")
    parser.add_argument("--env-path", default=str(PROJECT_ROOT / ".env"), help="Caminho do arquivo .env.")
    parser.add_argument("--host-url", default=None, help="Define também JARVIS_HOST_URL no .env.")
    parser.add_argument("--agent-id", default=None, help="Define também JARVIS_AGENT_ID no .env.")
    args = parser.parse_args()

    token = generate_token(32)
    if args.write_env:
        env_path = Path(args.env_path)
        write_token_to_env(env_path, token, host_url=args.host_url, agent_id=args.agent_id)
        print(f"Token gerado e salvo em: {env_path}")
        print("Copie o mesmo JARVIS_SHARED_TOKEN para o arquivo .env do PC Principal.")
    else:
        print(token)


if __name__ == "__main__":
    main()
