"""Routers modulares da API REST local do JARVIS Host."""

from .brain import router as brain_router
from .memory import router as memory_router
from .system import router as system_router
from .voice import router as voice_router
from .web import router as web_router

__all__ = [
    "brain_router",
    "memory_router",
    "system_router",
    "voice_router",
    "web_router",
]
