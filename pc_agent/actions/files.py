"""Descoberta segura (somente leitura) de arquivos em pastas conhecidas do usuário."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pc_agent.actions.apps import AppControlError
from pc_agent.actions.media_and_web import _known_folders
from shared.protocol import ErrorCode


def _resolve_allowed_root(folder_key: str) -> Path:
    mapping = _known_folders()
    target = mapping.get((folder_key or "").strip().lower())
    if target is None:
        raise AppControlError(
            ErrorCode.ACTION_NOT_ALLOWED,
            f"Pasta '{folder_key}' não está na lista autorizada. Opções: {', '.join(sorted(mapping.keys()))}.",
        )
    if not target.exists() or not target.is_dir():
        raise AppControlError(ErrorCode.APP_NOT_FOUND, f"Pasta não encontrada: {target}")
    return target.resolve()


def search_files(folder_key: str, query: str = "", extension: str = "", limit: int = 30) -> dict[str, Any]:
    """Busca somente-leitura por nome/extensão dentro de uma pasta autorizada."""
    root = _resolve_allowed_root(folder_key)
    safe_q = (query or "").strip().lower()
    safe_ext = (extension or "").strip().lower()
    if safe_ext and not safe_ext.startswith("."):
        safe_ext = "." + safe_ext
    safe_limit = max(1, min(int(limit), 100))

    matches: list[dict[str, Any]] = []
    scanned = 0
    max_scan = 2500

    for item in root.rglob("*"):
        if scanned >= max_scan or len(matches) >= safe_limit:
            break
        scanned += 1
        try:
            if not item.is_file():
                continue
            if safe_ext and item.suffix.lower() != safe_ext:
                continue
            if safe_q and safe_q not in item.name.lower():
                continue
            stat = item.stat()
            matches.append(
                {
                    "name": item.name,
                    "relative_path": str(item.relative_to(root)),
                    "extension": item.suffix.lower(),
                    "size_kb": round(stat.st_size / 1024.0, 1),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
        except OSError:
            continue

    return {
        "ok": True,
        "folder": folder_key,
        "root": str(root),
        "count": len(matches),
        "files": matches,
        "truncated": scanned >= max_scan,
    }


def get_file_info(folder_key: str, relative_path: str) -> dict[str, Any]:
    """Retorna metadados de um arquivo dentro de pasta autorizada (protege contra '..')."""
    root = _resolve_allowed_root(folder_key)
    rel = (relative_path or "").strip()
    if not rel:
        raise AppControlError(ErrorCode.INVALID_PARAMS, "Parâmetro 'relative_path' é obrigatório.")
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise AppControlError(ErrorCode.ACTION_NOT_ALLOWED, "Acesso fora da pasta autorizada bloqueado.") from exc
    if not candidate.exists():
        raise AppControlError(ErrorCode.APP_NOT_FOUND, f"Arquivo não encontrado: {rel}")

    stat = candidate.stat()
    return {
        "ok": True,
        "name": candidate.name,
        "relative_path": str(candidate.relative_to(root)),
        "is_file": candidate.is_file(),
        "extension": candidate.suffix.lower(),
        "size_bytes": stat.st_size,
        "size_kb": round(stat.st_size / 1024.0, 1),
        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
    }
