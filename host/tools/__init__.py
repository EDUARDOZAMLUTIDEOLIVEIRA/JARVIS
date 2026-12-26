"""Ferramentas locais do Host (Etapa 6: Pesquisa Web e extração segura)."""

from host.tools.web_search import (
    extract_readable_text,
    fetch_page_text,
    research_topic,
    sanitize_external_text,
    search_web,
)

__all__ = [
    "extract_readable_text",
    "fetch_page_text",
    "research_topic",
    "sanitize_external_text",
    "search_web",
]
