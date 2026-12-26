"""Testes dos utilitários locais instantâneos e proteção de autonomia multi-etapas."""

from __future__ import annotations

from datetime import datetime

from host.core.autonomy import split_multi_step_command
from host.core.brain.local_utils import get_current_time_date_pt, safe_calculate_pt
from host.core.brain.router import match_fast_intent


def test_time_date_and_safe_calculator():
    dt = datetime(2026, 12, 24, 20, 40)
    res_t = get_current_time_date_pt(now=dt)
    assert res_t["ok"] is True
    assert "20:40" in res_t["reply"]
    assert "dezembro" in res_t["reply"]

    assert safe_calculate_pt("25 vezes 4")["result"] == "100"
    assert safe_calculate_pt("20% de 180")["result"] == "36"
    assert safe_calculate_pt("raiz quadrada de 144")["result"] == "12"
    assert safe_calculate_pt("150 + 380")["result"] == "530"
    assert safe_calculate_pt("import os")["ok"] is False


def test_router_instant_helpers_and_autonomy_guard():
    t = match_fast_intent("que horas sao")
    assert t is not None and t.tool == "host.time_date"

    c = match_fast_intent("quanto é 20% de 180")
    assert c is not None and c.tool == "host.calc"

    h = match_fast_intent("como ta o notebook")
    assert h is not None and h.tool == "host.health"

    r = match_fast_intent("quais meus lembretes")
    assert r is not None and r.tool == "host.list_reminders"

    w = match_fast_intent("como ta o tempo em sao paulo")
    assert w is not None and w.tool == "web.search"

    # Mensagens de WhatsApp/pesquisa com "e" NÃO podem ser fatiadas em múltiplas etapas
    assert split_multi_step_command("manda mensagem pra mae dizendo boa noite e bom descanso") == []
    assert split_multi_step_command("pesquisa pinguim e urso") == []


def test_modes_repeat_and_stt_dedupe(tmp_path):
    from host.memory.store import MemoryStore
    from host.voice.stt import clean_stt_transcript, detect_wake_word

    mj = match_fast_intent("modo jogo")
    assert mj is not None and mj.tool == "pc.batch_run"
    assert len(mj.params["steps"]) == 2

    mf = match_fast_intent("modo filme")
    assert mf is not None and mf.tool == "pc.open_url" and mf.params["background"] is False

    me = match_fast_intent("modo estudo")
    assert me is not None and me.tool == "pc.batch_run"

    rep = match_fast_intent("repete ai")
    assert rep is not None and rep.tool == "host.repeat_last"

    # Vosk/Whisper cleanup + novos aliases
    assert clean_stt_transcript("abre abre o discord discord") == "abre o discord"
    ok, rem = detect_wake_word("hey jarvis abre abre a calculadora")
    assert ok is True and "calculadora" in rem and "abre abre" not in rem

    # SQLite WAL + search_history + reminders_pending
    store = MemoryStore(db_path=tmp_path / "mem_wal.sqlite3")
    store.log_history(kind="command", source="voice", prompt="modo jogo", response="Ativando modo jogo", tool="pc.batch_run", ok=True)
    store.add_reminder(text="tomar agua", due_at_iso="2099-01-01T00:00:00+00:00")
    assert len(store.search_history("jogo")) == 1
    st = store.stats()
    assert st["wal_enabled"] is True
    assert st["reminders_pending"] == 1
