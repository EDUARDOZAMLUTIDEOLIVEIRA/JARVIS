"""Testes da Etapa 7 — Filtro seletivo de memória, SQLite, poda automática e API."""

from __future__ import annotations

from pathlib import Path

import httpx

from host.core.config import HostConfig
from host.memory.filter import evaluate_memory_candidate
from host.memory.store import MemoryStore
from shared import generate_token
from tests.conftest import get_free_port, run_host_server


def test_memory_filter_keeps_only_important_and_blocks_secrets():
    # Efêmeros / triviais devem ser DESCARTADOS
    for trivial in (
        "oi",
        "obrigado jarvis",
        "aumenta o volume",
        "pula essa musica",
        "como ta o pc?",
        "desliga o pc",
        "tudo certo por ai",
    ):
        dec = evaluate_memory_candidate(trivial)
        assert dec.should_store is False, f"Não deveria salvar: {trivial}"

    # Segredos DEVEM ser bloqueados
    for secret in (
        "lembra que minha senha do email e 123456",
        "meu token secreto e abcdef12345",
        "meu cpf e 123.456.789-00",
    ):
        dec = evaluate_memory_candidate(secret)
        assert dec.should_store is False
        assert dec.reason == "dado_sensivel_bloqueado"

    # Importantes DEVEM ser aceitos
    exp = evaluate_memory_candidate("lembra que eu trabalho de madrugada")
    assert exp.should_store is True
    assert exp.category == "explicit"
    assert exp.importance == 5

    pref = evaluate_memory_candidate("eu prefiro respostas curtas e diretas")
    assert pref.should_store is True
    assert pref.category == "preference"

    proj = evaluate_memory_candidate("estou trabalhando em um assistente chamado jarvis")
    assert proj.should_store is True
    assert proj.category == "project"


def test_memory_store_crud_and_auto_pruning(tmp_path: Path):
    db_file = tmp_path / "test_mem.sqlite3"
    store = MemoryStore(db_path=db_file, max_history_rows=50, max_research_rows=20)

    # Salva apenas importante
    dec1, saved1 = store.remember_if_important("aumenta o volume ai")
    assert not dec1.should_store and saved1 is None

    dec2, saved2 = store.remember_if_important("lembra que eu gosto de rock")
    assert dec2.should_store and saved2 is not None

    # Update + busca relevante + delete
    updated = store.update_memory(saved2["id"], "gosto de rock e metal", importance=5)
    assert updated is not None and "metal" in updated["value"]

    relevant = store.search_relevant_memories("qual tipo de rock voce recomenda")
    assert len(relevant) >= 1
    assert "metal" in relevant[0]["value"]

    assert store.delete_memory(saved2["id"]) is True
    assert store.list_memories() == []

    # Testa poda automática para manter o banco sempre leve
    for i in range(65):
        store.log_history("command", "text", f"cmd {i}", f"resp {i}", ok=True)
    for i in range(30):
        store.log_research(f"query {i}", f"summary {i}", [{"title": "Fonte", "url": "https://exemplo.com"}])

    st = store.stats()
    assert st["history_count"] == 50
    assert st["research_count"] == 20
    assert st["db_size_kb"] > 0


async def test_memory_api_and_brain_explicit_remember(tmp_path: Path):
    port = get_free_port()
    token = generate_token()
    cfg = HostConfig(
        bind_host="127.0.0.1",
        port=port,
        shared_token=token,
        memory_db_path=str(tmp_path / "api_memory.sqlite3"),
    )

    with run_host_server(cfg) as base_url:
        async with httpx.AsyncClient(base_url=base_url, timeout=8.0) as client:
            stats = await client.get("/api/memory/stats")
            assert stats.status_code == 200
            assert "fts5_enabled" in stats.json()

            # 1. Cria, consulta, atualiza e apaga manualmente
            created = await client.post(
                "/api/memory/items",
                json={"category": "manual", "key": "teste_api", "value": "valor inicial", "importance": 3},
            )
            assert created.status_code == 200
            mem_id = created.json()["item"]["id"]

            listed = await client.get("/api/memory/items?query=teste_api")
            assert listed.status_code == 200
            assert any(m["id"] == mem_id for m in listed.json()["items"])

            upd = await client.put(f"/api/memory/items/{mem_id}", json={"value": "valor atualizado", "importance": 4})
            assert upd.status_code == 200
            assert upd.json()["item"]["value"] == "valor atualizado"

            deleted = await client.delete(f"/api/memory/items/{mem_id}")
            assert deleted.status_code == 200

            # 2. Testa comando "lembra que..." via /api/brain/chat (isolado em tmp_path!)
            chat = await client.post(
                "/api/brain/chat",
                json={"message": "lembra que meu monitor principal tem 144hz"},
            )
            assert chat.status_code == 200
            body = chat.json()
            assert body["route"] == "memory_store"
            assert "144hz" in body["reply"].lower()
