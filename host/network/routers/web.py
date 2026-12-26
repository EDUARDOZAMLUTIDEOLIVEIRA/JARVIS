"""Endpoints locais de Pesquisa Web (/api/web/*)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from host.core.state import JarvisStatus
from host.tools.web_search import research_topic, search_web

router = APIRouter(prefix="/api/web", tags=["web"])


class WebSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    max_results: int = Field(default=5, ge=1, le=10)
    max_pages: int = Field(default=2, ge=0, le=4)


@router.post("/search")
async def api_web_search(body: WebSearchRequest, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    state_hub = request.app.state.state_hub
    await state_hub.set_status(
        JarvisStatus.SEARCHING,
        activity=f"Pesquisando: {body.query[:90]}",
        detail="Consultando DuckDuckGo...",
        source="web",
    )
    try:
        results = await asyncio.to_thread(search_web, body.query, body.max_results)
        await state_hub.set_status(
            JarvisStatus.RESPONDING,
            activity=f"{len(results)} fontes encontradas",
            detail=body.query[:90],
            source="web",
            auto_idle_seconds=3.0,
        )
        return JSONResponse(status_code=200, content={"ok": True, "query": body.query, "results": results})
    except Exception as exc:
        await state_hub.set_status(JarvisStatus.IDLE)
        return JSONResponse(status_code=502, content={"ok": False, "message": str(exc)})


@router.post("/research")
async def api_web_research(body: WebSearchRequest, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    state_hub = request.app.state.state_hub
    await state_hub.set_status(
        JarvisStatus.SEARCHING,
        activity=f"Analisando fontes: {body.query[:90]}",
        detail="Lendo páginas e verificando segurança...",
        source="web",
    )
    data = await asyncio.to_thread(research_topic, body.query, body.max_results, body.max_pages)
    await state_hub.set_status(
        JarvisStatus.RESPONDING,
        activity=f"Pesquisa concluída ({len(data.get('sources', []))} fontes)",
        detail=body.query[:90],
        source="web",
        auto_idle_seconds=3.5,
    )
    return JSONResponse(status_code=200 if data.get("ok") else 502, content=data)
