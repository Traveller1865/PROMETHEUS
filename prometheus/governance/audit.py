"""Append-only, hash-chained audit log (Level 0).

Each entry's hash covers its content plus the previous entry's hash, so any
edit or deletion of history is detectable with verify().
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..db import Database, dumps, now

GENESIS = "0" * 64


def _digest(prev_hash: str, ts: str, actor: str, event: str, objective_id: str | None,
            task_id: str | None, summary: str, data: str) -> str:
    payload = "|".join([prev_hash, ts, actor, event, objective_id or "", task_id or "", summary, data])
    return hashlib.sha256(payload.encode()).hexdigest()


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    def record(self, actor: str, event: str, summary: str, *, objective_id: str | None = None,
               task_id: str | None = None, data: dict[str, Any] | None = None) -> str:
        data_s = dumps(data or {})
        with self.db.lock:
            last = self.db.one("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            ts = now()
            h = _digest(prev, ts, actor, event, objective_id, task_id, summary, data_s)
            self.db.execute(
                "INSERT INTO audit_log(ts,actor,event,objective_id,task_id,summary,data,prev_hash,hash)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (ts, actor, event, objective_id, task_id, summary, data_s, prev, h),
            )
        return h

    def entries(self, objective_id: str | None = None, limit: int = 200, event_prefix: str | None = None) -> list[dict]:
        sql = "SELECT * FROM audit_log WHERE 1=1"
        params: list[Any] = []
        if objective_id:
            sql += " AND objective_id=?"
            params.append(objective_id)
        if event_prefix:
            sql += " AND event LIKE ?"
            params.append(event_prefix + "%")
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(limit)
        return self.db.all(sql, params)

    def verify(self) -> tuple[bool, int | None]:
        """Return (ok, first_bad_seq)."""
        prev = GENESIS
        for row in self.db.all("SELECT * FROM audit_log ORDER BY seq ASC"):
            if row["prev_hash"] != prev:
                return False, row["seq"]
            expect = _digest(prev, row["ts"], row["actor"], row["event"], row["objective_id"],
                             row["task_id"], row["summary"], row["data"])
            if expect != row["hash"]:
                return False, row["seq"]
            prev = row["hash"]
        return True, None
