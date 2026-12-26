"""Baixa os modelos gratuitos e offline de Voz PT-BR para o Notebook (Vosk + Piper).

- Vosk small PT-BR (~31 MB) — palavra de ativação "JARVIS" e STT em CPU.
- Piper pt_BR-faber-medium (~63 MB) — voz masculina neural PT-BR offline.
"""

from __future__ import annotations

import shutil
import urllib.request
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VOSK_URL = "https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip"
VOSK_DEST = PROJECT_ROOT / "host" / "models" / "vosk"
PIPER_DEST = PROJECT_ROOT / "host" / "models" / "piper"
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/pt/pt_BR/faber/medium"
PIPER_FILES = ("pt_BR-faber-medium.onnx", "pt_BR-faber-medium.onnx.json")


def _download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Baixando {target.name}...")
    with urllib.request.urlopen(url, timeout=120) as resp, target.open("wb") as out:
        shutil.copyfileobj(resp, out)
    mb = target.stat().st_size / (1024 * 1024)
    print(f"  [OK] {target.name} ({mb:.1f} MB)")


def download_vosk() -> None:
    model_dir = VOSK_DEST / "vosk-model-small-pt-0.3"
    if (model_dir / "am").exists() or (model_dir / "final.mdl").exists():
        print(f"[SKIP] Vosk PT-BR já instalado em {model_dir}")
        return
    VOSK_DEST.mkdir(parents=True, exist_ok=True)
    zip_path = VOSK_DEST / "vosk-model-small-pt-0.3.zip"
    _download(VOSK_URL, zip_path)
    print("Extraindo Vosk PT-BR...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(VOSK_DEST)
    zip_path.unlink(missing_ok=True)
    print(f"  [OK] Extraído em {model_dir}")


def download_piper() -> None:
    PIPER_DEST.mkdir(parents=True, exist_ok=True)
    for fname in PIPER_FILES:
        target = PIPER_DEST / fname
        if target.exists() and target.stat().st_size > 100:
            print(f"[SKIP] Piper {fname} já instalado")
            continue
        _download(f"{PIPER_BASE}/{fname}", target)


def main() -> None:
    print("=" * 60)
    print("  DOWNLOAD DOS MODELOS DE VOZ OFFLINE PT-BR (JARVIS)")
    print("=" * 60)
    download_vosk()
    download_piper()
    print("\nConcluído! Todos os modelos estão prontos para uso 100% offline.")


if __name__ == "__main__":
    main()
