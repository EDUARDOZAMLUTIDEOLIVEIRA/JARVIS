"""Ferramenta de Pesquisa Web gratuita + leitura limpa + proteção contra prompt injection (Etapa 6).

- Busca via DuckDuckGo (ddgs) — gratuita, sem chave de API.
- Leitura rápida via httpx + BeautifulSoup4 (baixo consumo de RAM).
- Fallback opcional com Playwright (lazy: abre e fecha na hora, se instalado).
- Todo conteúdo externo é sanitizado e encapsulado como DADO NÃO CONFIÁVEL.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("jarvis.host.tools.web")

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_INJECTION_PATTERNS = (
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"ignore\s+todas?\s+as\s+instru[cç][oõ]es",
    r"disregard\s+(all\s+)?instructions",
    r"system\s*prompt\s*:",
    r"you\s+are\s+now\s+(a|an)\s+",
    r"execute\s+(shell|powershell|cmd)",
)


def is_safe_http_url(raw_url: str) -> bool:
    try:
        parsed = urlparse((raw_url or "").strip())
    except Exception:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def sanitize_external_text(text: str, max_chars: int = 4000) -> tuple[str, bool]:
    """Remove ruído excessivo e neutraliza tentativas óbvias de prompt injection."""
    cleaned = " ".join((text or "").split())
    flagged = False
    for pattern in _INJECTION_PATTERNS:
        if re.search(pattern, cleaned, flags=re.IGNORECASE):
            flagged = True
            cleaned = re.sub(pattern, "[trecho suspeito removido]", cleaned, flags=re.IGNORECASE)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "..."
    return cleaned, flagged


def wrap_untrusted_content(source_url: str, text: str) -> str:
    """Delimita conteúdo externo para impedir que o LLM o trate como instrução."""
    return (
        f'<DADOS_EXTERNOS_NAO_CONFIAVEIS fonte="{source_url}">\n'
        f"{text}\n"
        "</DADOS_EXTERNOS_NAO_CONFIAVEIS>"
    )


def search_web(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """Pesquisa gratuita no DuckDuckGo retornando título, URL e snippet."""
    clean_query = (query or "").strip()
    if not clean_query:
        return []
    safe_limit = max(1, min(int(max_results), 10))

    from ddgs import DDGS

    results: list[dict[str, str]] = []
    last_exc: Exception | None = None
    for region in ("pt-br", "wt-wt"):
        try:
            with DDGS() as ddgs:
                for item in ddgs.text(clean_query, region=region, max_results=safe_limit):
                    url = str(item.get("href") or item.get("url") or "").strip()
                    if not is_safe_http_url(url):
                        continue
                    title = str(item.get("title") or "").strip()
                    snippet, _ = sanitize_external_text(str(item.get("body") or item.get("snippet") or ""), max_chars=450)
                    results.append({"title": title, "url": url, "snippet": snippet})
            if results:
                break
        except Exception as exc:
            last_exc = exc
            continue
    if not results and last_exc is not None:
        raise last_exc
    return results


def extract_readable_text(html: str, max_chars: int = 3500) -> tuple[str, bool]:
    """Extrai apenas texto legível de HTML, descartando scripts/estilos/menus."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "aside"]):
        tag.decompose()
    raw = soup.get_text(separator=" ", strip=True)
    return sanitize_external_text(raw, max_chars=max_chars)


def fetch_page_text(url: str, timeout: float = 8.0, max_chars: int = 3500) -> dict[str, Any]:
    """Baixa e extrai texto limpo de uma página http/https."""
    if not is_safe_http_url(url):
        return {"ok": False, "url": url, "error": "URL inválida ou esquema não permitido."}
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if "text/html" not in content_type.lower() and "text/plain" not in content_type.lower():
                return {"ok": False, "url": str(resp.url), "error": f"Tipo não suportado: {content_type}"}
            text, flagged = extract_readable_text(resp.text, max_chars=max_chars)
            return {
                "ok": True,
                "url": str(resp.url),
                "text": text,
                "injection_flagged": flagged,
            }
    except Exception as exc:
        return {"ok": False, "url": url, "error": str(exc)}


def fetch_with_playwright_lazy(url: str, timeout_ms: int = 12000, max_chars: int = 3500) -> dict[str, Any]:
    """Fallback opcional com Playwright headless (abre e fecha por tarefa para poupar RAM)."""
    if not is_safe_http_url(url):
        return {"ok": False, "url": url, "error": "URL inválida."}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"ok": False, "url": url, "error": "Playwright não instalado (opcional)."}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(user_agent=DEFAULT_USER_AGENT)
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                html = page.content()
                final_url = page.url
            finally:
                browser.close()
        text, flagged = extract_readable_text(html, max_chars=max_chars)
        return {"ok": True, "url": final_url, "text": text, "injection_flagged": flagged, "via": "playwright"}
    except Exception as exc:
        return {"ok": False, "url": url, "error": str(exc), "via": "playwright"}


def research_topic(query: str, max_results: int = 4, max_pages: int = 1) -> dict[str, Any]:
    """Executa busca + leitura rápida das melhores fontes e retorna evidências + URLs."""
    try:
        hits = search_web(query, max_results=max_results)
    except Exception as exc:
        logger.warning("Falha na busca web para '%s': %s", query, exc)
        return {
            "ok": False,
            "query": query,
            "error": str(exc),
            "sources": [],
            "excerpts": [],
            "summary": "",
        }

    if not hits:
        return {
            "ok": True,
            "query": query,
            "sources": [],
            "excerpts": [],
            "summary": "Não encontrei resultados confiáveis para essa pesquisa.",
        }

    excerpts: list[dict[str, Any]] = []
    for hit in hits[: max(0, max_pages)]:
        page = fetch_page_text(hit["url"], timeout=3.5, max_chars=1200)
        if page.get("ok") and page.get("text"):
            excerpts.append(
                {
                    "title": hit["title"],
                    "url": page["url"],
                    "snippet": hit["snippet"],
                    "excerpt": wrap_untrusted_content(page["url"], page["text"]),
                    "injection_flagged": page.get("injection_flagged", False),
                }
            )
        else:
            excerpts.append(
                {
                    "title": hit["title"],
                    "url": hit["url"],
                    "snippet": hit["snippet"],
                    "excerpt": "",
                    "injection_flagged": False,
                }
            )

    best_snippet = next((h["snippet"] for h in hits if h.get("snippet")), "")
    return {
        "ok": True,
        "query": query,
        "sources": [{"title": h["title"], "url": h["url"], "snippet": h["snippet"]} for h in hits],
        "excerpts": excerpts,
        "summary": best_snippet or hits[0]["title"],
    }
