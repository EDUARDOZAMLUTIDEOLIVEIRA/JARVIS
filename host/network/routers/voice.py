"""Endpoints locais de Voz e Áudio (/api/voice/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/voice", tags=["voice"])


class VoiceSpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class VoiceConfigRequest(BaseModel):
    wake_word: str | None = None
    output_target: str | None = None
    input_device_id: int | None = None
    output_device_id: int | None = None
    pc_agent_id: str | None = None
    pc_output_device_id: int | None = None
    voice_name: str | None = None
    volume: float | None = Field(default=None, ge=0.0, le=1.5)
    speed: float | None = Field(default=None, ge=0.6, le=1.6)


@router.get("/status")
async def api_voice_status(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return request.app.state.voice_manager.status_dict()


@router.get("/devices")
async def api_voice_devices(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return await request.app.state.voice_manager.get_all_devices()


@router.post("/config")
async def api_voice_config(body: VoiceConfigRequest, request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    vm = request.app.state.voice_manager
    cfg = vm.update_config(body.model_dump(exclude_unset=True))
    await request.app.state.state_hub.broadcast({"type": "voice", "voice": vm.status_dict()})
    return {"ok": True, "config": cfg.to_dict()}


@router.post("/start")
async def api_voice_start(request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    try:
        res = await request.app.state.voice_manager.start_listening()
        return JSONResponse(status_code=200, content=res)
    except Exception as exc:
        return JSONResponse(status_code=400, content={"ok": False, "message": str(exc)})


@router.post("/stop")
async def api_voice_stop(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return await request.app.state.voice_manager.stop_listening()


@router.post("/speak")
async def api_voice_speak(body: VoiceSpeakRequest, request: Request) -> JSONResponse:
    request.app.state.require_local_api(request)
    try:
        res = await request.app.state.voice_manager.speak(body.text)
        return JSONResponse(status_code=200, content=res)
    except Exception as exc:
        return JSONResponse(status_code=400, content={"ok": False, "message": str(exc)})


@router.post("/stop-speaking")
async def api_voice_stop_speaking(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return await request.app.state.voice_manager.stop_speaking()
