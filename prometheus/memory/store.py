"""Persistent memory, independent of any model.

Kinds: working, episodic, semantic, procedural, preference, system.
Trust:  verified (checked by deterministic evidence), operator (stated by the human),
        generated (model output, unverified), assumption, untrusted_external.
Retrieval: SQLite FTS5 keyword search (BM25). Vector retrieval is deferred until
keyword recall is shown to be insufficient (see DECISION_LOG D-007).
"""

from __future__ import annotations

import re
from typing import Any

from ..db import Database, dumps, loads, new_id, now

KINDS = ("working", "episodic", "semantic", "procedural", "preference", "system")
TRUST = ("verified", "operator", "generated", "assumption", "untrusted_external")
VALIDATION = ("unvalidated", "validated", "rejected")


def fts_query(text: str) -> str | None:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 2]
    if not words:
        return None
    return " OR ".join(dict.fromkeys(words))


class MemoryStore:
    def __init__(self, db: Database):
        self.db = db

    def add(self, kind: str, title: str, content: str, *, source: str, trust: str,
            tags: list[str] | None = None, confidence: float | None = None,
            objective_id: str | None = None, validation_status: str = "unvalidated") -> str:
        if kind not in KINDS:
            raise ValueError(f"unknown memory kind {kind}")
        if trust not in TRUST:
            raise ValueError(f"unknown trust level {trust}")
        if validation_status not in VALIDATION:
            raise ValueError(f"unknown validation status {validation_status}")
        mid = new_id("mem")
        ts = now()
        tags = tags or []
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO memories(id,kind,title,content,tags,source,trust,confidence,objective_id,"
                "validation_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, kind, title, content, dumps(tags), source, trust, confidence, objective_id,
                 validation_status, ts, ts),
            )
            self.db.execute("INSERT INTO memories_fts(id,title,content,tags) VALUES(?,?,?,?)",
                            (mid, title, content, " ".join(tags)))
        return mid

    def get(self, mid: str) -> dict | None:
        row = self.db.one("SELECT * FROM memories WHERE id=?", (mid,))
        return self._decode(row) if row else None

    def set_validation(self, mid: str, status: str) -> None:
        if status not in VALIDATION:
            raise ValueError(status)
        self.db.execute("UPDATE memories SET validation_status=?, updated_at=? WHERE id=?", (status, now(), mid))

    def list(self, kind: str | None = None, objective_id: str | None = None, limit: int = 100) -> list[dict]:
        sql, params = "SELECT * FROM memories WHERE 1=1", []
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        if objective_id:
            sql += " AND objective_id=?"
            params.append(objective_id)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return [self._decode(r) for r in self.db.all(sql, params)]

    def search(self, text: str, kinds: list[str] | None = None, limit: int = 8,
               exclude_rejected: bool = True) -> list[dict]:
        q = fts_query(text)
        if not q:
            return []
        rows = self.db.all(
            "SELECT m.*, bm25(memories_fts) AS score FROM memories_fts JOIN memories m ON m.id = memories_fts.id "
            "WHERE memories_fts MATCH ? ORDER BY score LIMIT ?", (q, limit * 4))
        out = []
        for r in rows:
            if kinds and r["kind"] not in kinds:
                continue
            if exclude_rejected and r["validation_status"] == "rejected":
                continue
            out.append(self._decode(r))
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _decode(row: dict[str, Any]) -> dict:
        row = dict(row)
        row["tags"] = loads(row.get("tags"), [])
        return row
