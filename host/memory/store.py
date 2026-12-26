"""Banco SQLite local de memória de longo prazo e histórico compacto (Etapa 7).

Recursos:
- Upsert por (category, key) para atualizar fatos em vez de duplicar.
- Poda automática de histórico e pesquisas antigas (mantém o arquivo sempre leve).
- Consulta, atualização e exclusão completas.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from host.core.config import PROJECT_ROOT
from host.memory.filter import MemoryDecision, evaluate_memory_candidate
from shared.protocol import utc_now_iso

DEFAULT_MEMORY_DB_PATH = PROJECT_ROOT / "host" / "data" / "jarvis_memory.sqlite3"


class MemoryStore:
    """Gerenciador thread-safe de memória seletiva e histórico persistente em SQLite."""

    def __init__(
        self,
        db_path: Path = DEFAULT_MEMORY_DB_PATH,
        max_history_rows: int = 500,
        max_research_rows: int = 150,
    ) -> None:
        self.db_path = Path(db_path)
        self.max_history_rows = max(50, int(max_history_rows))
        self.max_research_rows = max(20, int(max_research_rows))
        self._lock = threading.Lock()
        self._fts_enabled = False
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
            except sqlite3.OperationalError:
                pass
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    importance INTEGER NOT NULL DEFAULT 3,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(category, key)
                );

                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    source TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    response TEXT NOT NULL,
                    tool TEXT,
                    ok INTEGER NOT NULL DEFAULT 1,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS research_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    sources_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    due_at_iso TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_history_created ON history(id DESC);
                CREATE INDEX IF NOT EXISTS idx_memories_cat_imp ON memories(category, importance DESC);
                CREATE INDEX IF NOT EXISTS idx_reminders_status_due ON reminders(status, due_at_iso ASC);
                """
            )
            # Ativa índice FTS5 nativo do SQLite (0 MB extra de RAM, busca muito mais rápida)
            try:
                conn.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                        key, value, content='memories', content_rowid='id'
                    );
                    CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                        INSERT INTO memories_fts(rowid, key, value) VALUES (new.id, new.key, new.value);
                    END;
                    CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, key, value) VALUES('delete', old.id, old.key, old.value);
                    END;
                    CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, key, value) VALUES('delete', old.id, old.key, old.value);
                        INSERT INTO memories_fts(rowid, key, value) VALUES (new.id, new.key, new.value);
                    END;
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False

    def remember_if_important(self, text: str) -> tuple[MemoryDecision, dict[str, Any] | None]:
        """Aplica o filtro de importância e só salva se realmente valer a pena."""
        decision = evaluate_memory_candidate(text)
        if not decision.should_store:
            return decision, None
        saved = self.upsert_memory(
            category=decision.category,
            key=decision.key,
            value=decision.value,
            importance=decision.importance,
        )
        return decision, saved

    def upsert_memory(
        self,
        category: str,
        key: str,
        value: str,
        importance: int = 3,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        cat = (category or "general").strip().lower()[:40]
        clean_key = (key or "").strip().lower()[:120]
        clean_val = (value or "").strip()[:1000]
        safe_imp = max(1, min(5, int(importance)))
        if not clean_key or not clean_val:
            raise ValueError("Campos 'key' e 'value' são obrigatórios.")

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (category, key, value, importance, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value = excluded.value,
                    importance = MAX(memories.importance, excluded.importance),
                    updated_at = excluded.updated_at
                """,
                (cat, clean_key, clean_val, safe_imp, now, now),
            )
            row = conn.execute(
                "SELECT * FROM memories WHERE category = ? AND key = ?",
                (cat, clean_key),
            ).fetchone()
            return dict(row)

    def list_memories(
        self,
        category: str | None = None,
        query: str = "",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(category.strip().lower())
        if query:
            like = f"%{query.strip().lower()}%"
            clauses.append("(LOWER(key) LIKE ? OR LOWER(value) LIKE ?)")
            params.extend([like, like])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memories {where} ORDER BY importance DESC, updated_at DESC LIMIT ?"
        params.append(safe_limit)

        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def update_memory(
        self,
        memory_id: int,
        value: str,
        importance: int | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        clean_val = (value or "").strip()[:1000]
        if not clean_val:
            raise ValueError("Campo 'value' não pode ser vazio.")
        with self._lock, self._connect() as conn:
            if importance is not None:
                safe_imp = max(1, min(5, int(importance)))
                cur = conn.execute(
                    "UPDATE memories SET value = ?, importance = ?, updated_at = ? WHERE id = ?",
                    (clean_val, safe_imp, now, int(memory_id)),
                )
            else:
                cur = conn.execute(
                    "UPDATE memories SET value = ?, updated_at = ? WHERE id = ?",
                    (clean_val, now, int(memory_id)),
                )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (int(memory_id),)).fetchone()
            return dict(row) if row else None

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
            return cur.rowcount > 0

    def search_relevant_memories(self, text: str, limit: int = 5) -> list[dict[str, Any]]:
        """Recupera memórias mais relevantes via SQLite FTS5 (fallback automático por palavras-chave)."""
        safe_limit = max(1, limit)
        terms = [t for t in re.findall(r"[a-zA-ZÀ-ÿ0-9]{3,}", (text or "").lower())][:8]

        if self._fts_enabled and terms:
            fts_query = " OR ".join(f'"{t}"' for t in terms)
            try:
                with self._lock, self._connect() as conn:
                    rows = conn.execute(
                        """
                        SELECT m.*, bm25(memories_fts) AS rank
                        FROM memories_fts f
                        JOIN memories m ON m.id = f.rowid
                        WHERE memories_fts MATCH ?
                        ORDER BY rank ASC, m.importance DESC
                        LIMIT ?
                        """,
                        (fts_query, safe_limit),
                    ).fetchall()
                    if rows:
                        return [{k: r[k] for k in r.keys() if k != "rank"} for r in rows]
            except sqlite3.OperationalError:
                pass

        # Fallback por sobreposição de termos + memórias de importância máxima (5)
        all_rows = self.list_memories(limit=100)
        if not all_rows:
            return []
        term_set = set(terms)
        scored: list[tuple[int, dict[str, Any]]] = []
        for row in all_rows:
            haystack = f"{row['key']} {row['value']}".lower()
            overlap = sum(1 for t in term_set if t in haystack)
            score = overlap * 3 + int(row["importance"])
            if overlap > 0 or int(row["importance"]) >= 5:
                scored.append((score, row))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:safe_limit]]

    def log_history(
        self,
        kind: str,
        source: str,
        prompt: str,
        response: str,
        tool: str | None = None,
        ok: bool = True,
        error: str | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO history (kind, source, prompt, response, tool, ok, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kind[:40],
                    source[:30],
                    (prompt or "")[:500],
                    (response or "")[:1000],
                    tool[:60] if tool else None,
                    1 if ok else 0,
                    (error or "")[:500] if error else None,
                    now,
                ),
            )
            self._prune_table_locked(conn, "history", self.max_history_rows)

    def list_history(self, kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock, self._connect() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM history WHERE kind = ? ORDER BY id DESC LIMIT ?",
                    (kind.strip().lower(), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def log_research(self, query: str, summary: str, sources: list[dict[str, Any]]) -> None:
        now = utc_now_iso()
        compact_sources = [
            {"title": str(s.get("title", ""))[:160], "url": str(s.get("url", ""))[:300]}
            for s in (sources or [])[:5]
        ]
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO research_history (query, summary, sources_json, created_at) VALUES (?, ?, ?, ?)",
                (query[:300], summary[:800], json.dumps(compact_sources, ensure_ascii=False), now),
            )
            self._prune_table_locked(conn, "research_history", self.max_research_rows)

    def list_research(self, limit: int = 30) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_history ORDER BY id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["sources"] = json.loads(item.pop("sources_json", "[]"))
            except json.JSONDecodeError:
                item["sources"] = []
            result.append(item)
        return result

    def prune_all(self) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            h = self._prune_table_locked(conn, "history", self.max_history_rows)
            r = self._prune_table_locked(conn, "research_history", self.max_research_rows)
        return {"history_removed": h, "research_removed": r}

    @staticmethod
    def _prune_table_locked(conn: sqlite3.Connection, table: str, max_rows: int) -> int:
        if table not in {"history", "research_history"}:
            return 0
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        excess = int(count) - int(max_rows)
        if excess <= 0:
            return 0
        cur = conn.execute(
            f"DELETE FROM {table} WHERE id IN (SELECT id FROM {table} ORDER BY id ASC LIMIT ?)",
            (excess,),
        )
        return int(cur.rowcount)

    def search_history(self, query: str, limit: int = 30) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))
        q = (query or "").strip()
        if not q:
            return self.list_history(limit=safe_limit)
        pattern = f"%{q}%"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM history WHERE prompt LIKE ? OR response LIKE ? OR COALESCE(tool, '') LIKE ? "
                "ORDER BY id DESC LIMIT ?",
                (pattern, pattern, pattern, safe_limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def stats(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            mem_count = int(conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
            hist_count = int(conn.execute("SELECT COUNT(*) FROM history").fetchone()[0])
            res_count = int(conn.execute("SELECT COUNT(*) FROM research_history").fetchone()[0])
            rem_pending = int(conn.execute("SELECT COUNT(*) FROM reminders WHERE status = 'pending'").fetchone()[0])
        size_kb = round(self.db_path.stat().st_size / 1024.0, 1) if self.db_path.exists() else 0.0
        return {
            "db_path": str(self.db_path),
            "db_size_kb": size_kb,
            "fts5_enabled": self._fts_enabled,
            "wal_enabled": True,
            "memories_count": mem_count,
            "history_count": hist_count,
            "research_count": res_count,
            "reminders_pending": rem_pending,
            "limits": {
                "max_history_rows": self.max_history_rows,
                "max_research_rows": self.max_research_rows,
            },
        }

    # --- Lembretes persistentes em SQLite (Pacote C) ---
    def add_reminder(self, text: str, due_at_iso: str) -> dict[str, Any]:
        clean = (text or "").strip()[:300]
        due = (due_at_iso or "").strip()
        if not clean or not due:
            raise ValueError("Texto e horário do lembrete são obrigatórios.")
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (text, due_at_iso, status, created_at) VALUES (?, ?, 'pending', ?)",
                (clean, due, now),
            )
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_reminders(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM reminders WHERE status = ? ORDER BY due_at_iso ASC LIMIT ?",
                    (status, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM reminders ORDER BY due_at_iso ASC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def pop_due_reminders(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        current = now_iso or utc_now_iso()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM reminders WHERE status = 'pending' AND due_at_iso <= ? ORDER BY due_at_iso ASC",
                (current,),
            ).fetchall()
            due = [dict(r) for r in rows]
            if due:
                ids = [item["id"] for item in due]
                placeholders = ",".join("?" for _ in ids)
                conn.execute(f"UPDATE reminders SET status = 'triggered' WHERE id IN ({placeholders})", ids)
            return due

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (int(reminder_id),))
            return cur.rowcount > 0
