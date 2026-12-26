"""Filtro inteligente de memória: guarda apenas informações importantes e não sensíveis.

Evita que o banco SQLite cresça com conversas triviais ou comandos efêmeros
(ex.: "aumenta o volume", "pula essa", "oi", "valeu").
Também bloqueia armazenamento acidental de senhas, tokens, CPF e cartões.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class MemoryDecision:
    should_store: bool
    category: str = "general"
    key: str = ""
    value: str = ""
    importance: int = 0
    reason: str = ""


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").lower().strip())
    return " ".join("".join(ch for ch in nfkd if not unicodedata.combining(ch)).split())


# Nunca salvar segredos sem autorização explícita
_SENSITIVE_PATTERNS = (
    r"\bsenha\b",
    r"\bpassword\b",
    r"\btoken\b",
    r"\bapi[_\s-]?key\b",
    r"\bchave\s+privada\b",
    r"\bcpf\b",
    r"\bcartao\s+de\s+credito\b",
    r"\bcvv\b",
    r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b",  # padrão CPF
    r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b",  # padrão cartão
)

# Comandos/frases efêmeras que NUNCA devem virar memória de longo prazo
_EPHEMERAL_PATTERNS = (
    r"^(oi|ola|eae|salve|bom dia|boa tarde|boa noite|obrigado|obrigada|valeu|ok|beleza|blz|certo|show|tchau|ate mais)\b",
    r"\b(aumenta|abaixa|diminui|sobe|muta|mudo|pula|proxima|pausa|toca|volume|som|playlist)\b",
    r"\b(que horas sao|ping no pc|testa conexao|como ta o pc|status do pc|janelas abertas)\b",
    r"\b(desliga o pc|reinicia o pc|suspende o pc|bloqueia o pc)\b",
)

# Regras de alto valor (ordem: mais específico -> mais geral)
_EXPLICIT_TRIGGERS = (
    "lembra que ",
    "lembre que ",
    "memoriza que ",
    "memorize que ",
    "guarda que ",
    "nao esquece que ",
    "nao esqueca que ",
    "salva que ",
    "anota que ",
)

_PREFERENCE_TRIGGERS = (
    "eu prefiro ",
    "prefiro ",
    "sempre usa ",
    "sempre use ",
    "sempre que ",
    "nao gosto de ",
    "eu gosto de ",
    "meu favorito ",
    "minha favorita ",
    "me chamo ",
    "meu nome e ",
)

_PROJECT_TRIGGERS = (
    "meu projeto ",
    "estou trabalhando em ",
    "estou estudando ",
    "meu objetivo ",
    "minha meta ",
    "estou construindo ",
    "estou fazendo ",
)


def _slug_key(prefix: str, text: str) -> str:
    norm = _normalize(text)
    tokens = re.findall(r"[a-z0-9]+", norm)
    stop = {"que", "para", "com", "uma", "um", "de", "do", "da", "o", "a", "os", "as", "e", "eu", "meu", "minha"}
    core = [t for t in tokens if t not in stop][:4]
    if not core:
        core = tokens[:4]
    return f"{prefix}:{'_'.join(core)}" if core else prefix


def evaluate_memory_candidate(raw_text: str) -> MemoryDecision:
    """Decide se uma frase merece virar memória de longo prazo."""
    text = " ".join((raw_text or "").strip().split())
    if len(text) < 8 or len(text) > 500:
        return MemoryDecision(False, reason="tamanho_fora_do_intervalo")

    norm = _normalize(text)

    # 1. Bloqueio de segurança para dados sensíveis
    for pat in _SENSITIVE_PATTERNS:
        if re.search(pat, norm):
            return MemoryDecision(False, reason="dado_sensivel_bloqueado")

    # 2. Pedido explícito do usuário ("lembra que ...") tem prioridade máxima
    for trigger in _EXPLICIT_TRIGGERS:
        idx = norm.find(trigger)
        if idx != -1:
            content = text[idx + len(trigger) :].strip(" .!")
            if len(content) >= 5:
                return MemoryDecision(
                    should_store=True,
                    category="explicit",
                    key=_slug_key("explicit", content),
                    value=content,
                    importance=5,
                    reason="pedido_explicito",
                )

    # 3. Ignora conversa fiada / comandos efêmeros
    for pat in _EPHEMERAL_PATTERNS:
        if re.search(pat, norm):
            return MemoryDecision(False, reason="mensagem_efemera")

    # 4. Preferências e identidade
    for trigger in _PREFERENCE_TRIGGERS:
        if trigger in norm:
            return MemoryDecision(
                should_store=True,
                category="preference",
                key=_slug_key("pref", text),
                value=text,
                importance=4,
                reason="preferencia_ou_identidade",
            )

    # 5. Projetos, estudos e metas
    for trigger in _PROJECT_TRIGGERS:
        if trigger in norm:
            return MemoryDecision(
                should_store=True,
                category="project",
                key=_slug_key("proj", text),
                value=text,
                importance=4,
                reason="projeto_ou_meta",
            )

    # Tudo que não for claramente importante é descartado para manter o banco leve
    return MemoryDecision(False, reason="baixa_relevancia")
