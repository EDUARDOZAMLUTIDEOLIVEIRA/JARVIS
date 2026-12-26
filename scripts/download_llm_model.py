"""Baixa o modelo LLM quantizado gratuito (Qwen2.5 GGUF) para rodar offline em CPU.

Opções:
  - 1.5b (padrão seguro para 8 GB RAM): ~1.0 GB
  - 3b   (opcional, mais inteligente): ~2.0 GB
"""

from __future__ import annotations

import argparse
import shutil
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LLM_DIR = PROJECT_ROOT / "host" / "models" / "llm"

MODELS = {
    "1.5b": (
        "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    ),
    "3b": (
        "qwen2.5-3b-instruct-q4_k_m.gguf",
        "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Baixa modelo Qwen2.5 GGUF para o JARVIS.")
    parser.add_argument("--size", choices=("1.5b", "3b"), default="1.5b", help="Tamanho do modelo (padrão: 1.5b).")
    args = parser.parse_args()

    filename, url = MODELS[args.size]
    LLM_DIR.mkdir(parents=True, exist_ok=True)
    target = LLM_DIR / filename

    if target.exists() and target.stat().st_size > 100 * 1024 * 1024:
        print(f"[SKIP] Modelo já instalado: {target} ({target.stat().st_size / (1024**2):.0f} MB)")
        return

    print(f"Baixando {filename} (pode levar alguns minutos)...")
    print(f"Origem: {url}")
    with urllib.request.urlopen(url, timeout=600) as resp, target.open("wb") as out:
        shutil.copyfileobj(resp, out)
    mb = target.stat().st_size / (1024 * 1024)
    print(f"[OK] Salvo em {target} ({mb:.1f} MB)")


if __name__ == "__main__":
    main()
