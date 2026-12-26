"""Cérebro local do J.A.R.V.I.S. (Etapa 5: LLM quantizado em CPU + roteador híbrido + ferramentas)."""

from host.core.brain.config import BrainConfig, load_brain_config, save_brain_config
from host.core.brain.engine import JarvisBrain

__all__ = [
    "BrainConfig",
    "JarvisBrain",
    "load_brain_config",
    "save_brain_config",
]
