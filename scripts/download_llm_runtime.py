"""Baixa o runtime oficial CPU do llama.cpp (llama-server.exe) para Windows x64.

Por que usar llama-server.exe em vez de llama-cpp-python no Notebook (i5 10a gen, 8 GB RAM):
1. Dispatch automatico de instrucoes CPU (evita crash 0xc000001d de wheels mal compiladas).
2. Ao descarregar o modelo, o Windows recupera 100% da RAM (~1.0 GB) imediatamente.
"""

from __future__ import annotations

import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEST_DIR = PROJECT_ROOT / "host" / "models" / "llama_cpp"
API_URL = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10"


def main() -> None:
    if (DEST_DIR / "llama-server.exe").exists():
        print(f"[SKIP] llama-server.exe já instalado em {DEST_DIR}")
        return

    print("Consultando releases oficiais recentes do ggml-org/llama.cpp...")
    req = urllib.request.Request(API_URL, headers={"User-Agent": "JARVIS-Setup/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode("utf-8"))

    tag = "unknown"
    chosen = None
    for release in releases:
        assets = release.get("assets", [])
        match = next(
            (a for a in assets if str(a.get("name", "")).endswith("bin-win-cpu-x64.zip")),
            None,
        )
        if match is not None:
            tag = release.get("tag_name", "unknown")
            chosen = match
            break
    if chosen is None:
        raise SystemExit("Asset win-cpu-x64.zip não encontrado nos últimos releases.")

    name = chosen["name"]
    url = chosen["browser_download_url"]
    DEST_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = DEST_DIR / name

    print(f"Baixando {name} ({tag})...")
    dl_req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-Setup/1.0"})
    with urllib.request.urlopen(dl_req, timeout=180) as resp, zip_path.open("wb") as out:
        shutil.copyfileobj(resp, out)

    print("Extraindo binários CPU...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(DEST_DIR)
    zip_path.unlink(missing_ok=True)

    # Alguns releases colocam os arquivos em subpasta
    server_exe = next(DEST_DIR.rglob("llama-server.exe"), None)
    if server_exe is None:
        raise SystemExit("llama-server.exe não encontrado após extração.")
    if server_exe.parent != DEST_DIR:
        for item in server_exe.parent.iterdir():
            target = DEST_DIR / item.name
            if not target.exists():
                shutil.move(str(item), str(target))

    print(f"[OK] llama-server.exe pronto em {DEST_DIR / 'llama-server.exe'}")


if __name__ == "__main__":
    main()
