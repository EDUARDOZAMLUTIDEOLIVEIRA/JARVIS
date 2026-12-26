"""Utilitários locais instantâneos (< 1 ms, zero IA, zero eval) para o Cérebro do J.A.R.V.I.S."""

from __future__ import annotations

import ast
import math
import operator
import re
from datetime import datetime
from typing import Any

_WEEKDAYS_PT = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)

_MONTHS_PT = (
    "",
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)

_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: lambda a, b: a**b if abs(b) <= 100 else (_ for _ in ()).throw(ValueError("Expoente muito alto")),
}

_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def get_current_time_date_pt(now: datetime | None = None) -> dict[str, Any]:
    """Retorna hora, data e dia da semana em português natural."""
    dt = now or datetime.now()
    weekday = _WEEKDAYS_PT[dt.weekday()]
    month = _MONTHS_PT[dt.month]
    time_str = dt.strftime("%H:%M")
    date_str = f"{dt.day} de {month} de {dt.year}"
    return {
        "ok": True,
        "time": time_str,
        "date": date_str,
        "weekday": weekday,
        "reply": f"Agora são {time_str} de {weekday}, {date_str}, senhor.",
    }


def _eval_ast_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        return float(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return float(_UNARY_OPS[type(node.op)](_eval_ast_node(node.operand)))
    raise ValueError("Expressão matemática não suportada.")


def safe_calculate_pt(raw_expr: str) -> dict[str, Any]:
    """Avalia expressões matemáticas em PT-BR usando AST restrita (sem eval)."""
    text = (raw_expr or "").lower().strip()
    if not text:
        return {"ok": False, "message": "Expressão vazia."}

    # Caso especial: "raiz quadrada de X"
    sqrt_m = re.search(r"raiz\s+(?:quadrada\s+)?(?:de\s+)?(\d+(?:[.,]\d+)?)", text)
    if sqrt_m:
        val = float(sqrt_m.group(1).replace(",", "."))
        if val < 0:
            return {"ok": False, "message": "Não calculo raiz quadrada real de número negativo."}
        res = math.sqrt(val)
        fmt = _format_number(res)
        return {"ok": True, "expression": f"√{sqrt_m.group(1)}", "result": fmt, "reply": f"A raiz quadrada de {sqrt_m.group(1)} é {fmt}."}

    # Caso especial: "X% de Y" ou "X por cento de Y"
    pct_m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|por\s+cento)\s+de\s+(\d+(?:[.,]\d+)?)", text)
    if pct_m:
        pct = float(pct_m.group(1).replace(",", "."))
        base = float(pct_m.group(2).replace(",", "."))
        res = (pct / 100.0) * base
        fmt = _format_number(res)
        return {"ok": True, "expression": f"{pct}% de {base}", "result": fmt, "reply": f"{pct_m.group(1)}% de {pct_m.group(2)} é {fmt}."}

    expr = text
    replacements = (
        (r"\bmais\b", "+"),
        (r"\bmenos\b", "-"),
        (r"\b(?:vezes|multiplicado\s+por|x)\b", "*"),
        (r"\b(?:dividido\s+por|sobre)\b", "/"),
        (r"\belevado\s+a\b", "**"),
        (r",", "."),
    )
    for pattern, repl in replacements:
        expr = re.sub(pattern, repl, expr)
    expr = re.sub(r"[^0-9+\-*/().\s]", "", expr).strip()
    if not expr or not re.search(r"\d", expr) or not re.search(r"[+\-*/]", expr):
        return {"ok": False, "message": "Não identifiquei uma conta válida."}

    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_ast_node(tree)
    except (SyntaxError, ValueError, ZeroDivisionError) as exc:
        return {"ok": False, "message": f"Erro ao calcular: {exc}"}

    fmt = _format_number(val)
    return {"ok": True, "expression": expr, "result": fmt, "reply": f"O resultado é {fmt}, senhor."}


def _format_number(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.4f}".rstrip("0").rstrip(".").replace(".", ",")
