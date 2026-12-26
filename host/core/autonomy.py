"""Autonomia multi-etapas, interrupção de emergência e monitoramento do Notebook (Etapa 8)."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any

import psutil

if TYPE_CHECKING:
    from host.core.brain.router import ToolIntent

logger = logging.getLogger("jarvis.host.autonomy")

_SPLIT_PATTERN = re.compile(r"\s*(?:;\s*|\b(?:depois|em\s+seguida|e\s+tamb[eé]m|e\s+depois)\b|\s+e\s+)\s*", re.IGNORECASE)


def split_multi_step_command(raw_text: str) -> list["ToolIntent"]:
    """Divide pedidos compostos em etapas ordenadas somente se >= 2 etapas forem válidas.

    Exemplo:
      "abre o spotify e aumenta o volume" -> [ToolIntent(pc.open_url), ToolIntent(pc.media)]
      "como ta a memoria do pc?"          -> [] (tratado como comando simples)
    """
    from host.core.brain.router import match_fast_intent

    text = (raw_text or "").strip()
    if not text:
        return []

    # Não dividir comandos de envio de mensagem ou pesquisa (o "e" costuma fazer parte do texto/consulta)
    low = text.lower()
    if re.match(r"^(?:mand[ae]|mandar|envi[ae]|enviar|escrev[ae]|escrever|pesquis[ae]|pesquisar|procur[ae]|procurar|busc[ae]|buscar)\b", low):
        return []

    parts = [p.strip(" ,.") for p in _SPLIT_PATTERN.split(text) if p.strip(" ,.")]
    if len(parts) < 2:
        return []

    intents: list[ToolIntent] = []
    for part in parts:
        intent = match_fast_intent(part)
        if intent is None:
            return []
        intents.append(intent)
    return intents


def get_host_resource_health() -> dict[str, Any]:
    """Monitora RAM e CPU do próprio Notebook (Host)."""
    vm = psutil.virtual_memory()
    proc = psutil.Process()
    return {
        "host_ram_total_gb": round(vm.total / (1024**3), 2),
        "host_ram_used_gb": round(vm.used / (1024**3), 2),
        "host_ram_available_gb": round(vm.available / (1024**3), 2),
        "host_ram_percent": round(vm.percent, 1),
        "host_cpu_percent": round(psutil.cpu_percent(interval=0.05), 1),
        "jarvis_process_ram_mb": round(proc.memory_info().rss / (1024**2), 1),
        "memory_pressure": vm.percent >= 85.0,
    }


class EmergencyController:
    """Mantém sinal de interrupção de emergência para cancelar tarefas em andamento."""

    def __init__(self) -> None:
        self._cancel_flag = asyncio.Event()
        self.active_task_name: str = ""

    def begin_task(self, name: str) -> None:
        self._cancel_flag.clear()
        self.active_task_name = name

    def end_task(self) -> None:
        self.active_task_name = ""

    def trigger_stop(self) -> None:
        self._cancel_flag.set()
        logger.warning("PARADA DE EMERGÊNCIA acionada pelo usuário.")

    def is_cancelled(self) -> bool:
        return self._cancel_flag.is_set()

    def clear(self) -> None:
        self._cancel_flag.clear()
