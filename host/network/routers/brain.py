"""Endpoints locais do Cérebro / IA Local (/api/brain/*)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logger = logging.getLogger("jarvis.host.routers.brain")

router = APIRouter(prefix="/api/brain", tags=["brain"])


class BrainChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    speak: bool = False


class BrainConfigRequest(BaseModel):
    model_filename: str | None = None
    n_ctx: int | None = Field(default=None, ge=512, le=4096)
    n_threads: int | None = Field(default=None, ge=1, le=8)
    temperature: float | None = Field(default=None, ge=0.0, le=1.2)
    max_tokens: int | None = Field(default=None, ge=64, le=1024)
    idle_unload_seconds: int | None = Field(default=None, ge=0, le=3600)
    use_fast_router: bool | None = None


@router.get("/status")
async def api_brain_status(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return request.app.state.brain.status_dict()


@router.post("/config")
async def api_brain_config(body: BrainConfigRequest, request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    cfg = request.app.state.brain.update_config(body.model_dump(exclude_unset=True))
    return {"ok": True, "config": cfg.to_dict()}


@router.post("/chat")
async def api_brain_chat(body: BrainChatRequest, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    brain = request.app.state.brain
    vm = request.app.state.voice_manager
    res = await brain.process_message(body.message, source="text")
    if body.speak and res.get("reply") and vm.tts.is_voice_installed(vm.config.voice_name):
        try:
            await vm.speak(res["reply"])
        except Exception as exc:
            logger.warning("Falha ao falar resposta: %s", exc)
    return JSONResponse(status_code=200, content=res)


@router.post("/unload")
async def api_brain_unload(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {"ok": True, "unloaded": request.app.state.brain.unload_model()}


@router.post("/clear-history")
async def api_brain_clear_history(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    request.app.state.brain.clear_history()
    return {"ok": True}
