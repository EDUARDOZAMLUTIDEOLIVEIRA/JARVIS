"""Endpoints locais de Saúde do Host, Otimização de RAM e Parada de Emergência."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from host.core.autonomy import get_host_resource_health
from host.core.state import JarvisStatus

router = APIRouter(tags=["system"])


@router.get("/api/host/health")
async def api_host_health(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    return {
        "ok": True,
        "resources": get_host_resource_health(),
        "brain_loaded": request.app.state.brain.llm.is_loaded(),
        "voice_listening": request.app.state.voice_manager.status_dict()["listening"],
        "memory": request.app.state.memory.stats(),
    }


@router.post("/api/host/optimize-memory")
async def api_host_optimize_memory(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    llm_unloaded = request.app.state.brain.unload_model()
    request.app.state.voice_manager.tts.unload()
    whisper_unloaded = request.app.state.voice_manager.whisper.unload()
    pruned = request.app.state.memory.prune_all()
    return {
        "ok": True,
        "llm_unloaded": llm_unloaded,
        "tts_unloaded": True,
        "whisper_unloaded": whisper_unloaded,
        "pruned": pruned,
        "resources": get_host_resource_health(),
    }


@router.post("/api/emergency-stop")
async def api_emergency_stop(request: Request) -> dict[str, Any]:
    request.app.state.require_local_api(request)
    approvals = request.app.state.approvals
    state_hub = request.app.state.state_hub
    registry = request.app.state.registry

    request.app.state.emergency.trigger_stop()
    await request.app.state.voice_manager.stop_speaking()

    cleared = 0
    for req in approvals.list_pending():
        if approvals.pop(req["id"]) is not None:
            cleared += 1

    await state_hub.broadcast({"type": "approvals", "approvals": approvals.list_pending()})
    registry.record_event("system.emergency_stop", None, {"approvals_cleared": cleared})
    await state_hub.set_status(
        JarvisStatus.RESPONDING,
        activity="Interrupção de emergência ativada",
        detail=f"Ações pendentes canceladas: {cleared}",
        source="emergency",
        auto_idle_seconds=3.0,
    )
    return {"ok": True, "stopped": True, "approvals_cleared": cleared}
