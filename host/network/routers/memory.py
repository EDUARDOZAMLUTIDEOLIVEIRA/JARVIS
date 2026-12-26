"""Endpoints locais de Memória Seletiva SQLite (/api/memory/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/memory", tags=["memory"])


class MemoryItemCreateRequest(BaseModel):
    category: str = Field(default="manual", min_length=1, max_length=40)
    key: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., min_length=1, max_length=1000)
    importance: int = Field(default=3, ge=1, le=5)


class MemoryItemUpdateRequest(BaseModel):
    value: str = Field(..., min_length=1, max_length=1000)
    importance: int | None = Field(default=None, ge=1, le=5)


class ReminderCreateRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=300)
    due_at_iso: str = Field(..., min_length=8, max_length=64)


@router.get("/stats")
async def api_memory_stats(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return request.app.state.memory.stats()


@router.get("/items")
async def api_memory_list(
    request: Request,
    category: str | None = None,
    query: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {"items": request.app.state.memory.list_memories(category=category, query=query, limit=limit)}


@router.post("/items")
async def api_memory_create(body: MemoryItemCreateRequest, request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    item = request.app.state.memory.upsert_memory(
        category=body.category,
        key=body.key,
        value=body.value,
        importance=body.importance,
    )
    return {"ok": True, "item": item}


@router.put("/items/{memory_id}")
async def api_memory_update(memory_id: int, body: MemoryItemUpdateRequest, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    item = request.app.state.memory.update_memory(
        memory_id=memory_id,
        value=body.value,
        importance=body.importance,
    )
    if item is None:
        return JSONResponse(status_code=404, content={"ok": False, "message": "Memória não encontrada."})
    return JSONResponse(status_code=200, content={"ok": True, "item": item})


@router.delete("/items/{memory_id}")
async def api_memory_delete(memory_id: int, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    deleted = request.app.state.memory.delete_memory(memory_id)
    if not deleted:
        return JSONResponse(status_code=404, content={"ok": False, "message": "Memória não encontrada."})
    return JSONResponse(status_code=200, content={"ok": True, "deleted": True})


@router.get("/history")
async def api_memory_history(
    request: Request,
    kind: str | None = None,
    query: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    if query.strip():
        return {"items": request.app.state.memory.search_history(query=query, limit=limit)}
    return {"items": request.app.state.memory.list_history(kind=kind, limit=limit)}


@router.get("/research")
async def api_memory_research(request: Request, limit: int = 30) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {"items": request.app.state.memory.list_research(limit=limit)}


@router.post("/prune")
async def api_memory_prune(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {"ok": True, "removed": request.app.state.memory.prune_all()}


@router.get("/reminders")
async def api_reminders_list(request: Request, status: str | None = None, limit: int = 50) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {"items": request.app.state.memory.list_reminders(status=status, limit=limit)}


@router.post("/reminders")
async def api_reminders_create(body: ReminderCreateRequest, request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    item = request.app.state.memory.add_reminder(text=body.text, due_at_iso=body.due_at_iso)
    return {"ok": True, "item": item}


@router.delete("/reminders/{reminder_id}")
async def api_reminders_delete(reminder_id: int, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    deleted = request.app.state.memory.delete_reminder(reminder_id)
    if not deleted:
        return JSONResponse(status_code=404, content={"ok": False, "message": "Lembrete não encontrado."})
    return JSONResponse(status_code=200, content={"ok": True, "deleted": True})
