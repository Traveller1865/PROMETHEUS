"""Skill library: executable procedural memory.

Lifecycle: proposed (by the agent, with test evidence) -> approved | rejected (by the operator).
Only approved skills are offered to the planner and can be invoked.
"""

from __future__ import annotations

import re

from ..db import Database, dumps, loads, new_id, now


class SkillLibrary:
    def __init__(self, db: Database):
        self.db = db

    def propose(self, *, name: str, description: str, code: str, test_code: str, usage: str,
                capabilities: list[str], limitations: list[str], evidence: dict, objective_id: str | None) -> dict:
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", name):
            raise ValueError("skill name must be snake_case, 2-41 chars")
        prev = self.db.one("SELECT MAX(version) AS v FROM skills WHERE name=?", (name,))
        version = (prev["v"] or 0) + 1
        sid = new_id("skill")
        self.db.execute(
            "INSERT INTO skills(id,name,version,description,code,test_code,usage,capabilities,limitations,status,"
            "objective_id,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, name, version, description, code, test_code, usage, dumps(capabilities), dumps(limitations),
             "proposed", objective_id, dumps(evidence), now()))
        return self.get(sid)

    def decide(self, sid: str, approve: bool) -> dict:
        status = "approved" if approve else "rejected"
        with self.db.transaction():
            skill = self.get(sid)
            if not skill:
                raise KeyError(sid)
            if approve:  # only one approved version per name is active
                self.db.execute("UPDATE skills SET status='superseded' WHERE name=? AND status='approved'",
                                (skill["name"],))
            self.db.execute("UPDATE skills SET status=?, decided_at=? WHERE id=?", (status, now(), sid))
        return self.get(sid)

    def get(self, sid: str) -> dict | None:
        row = self.db.one("SELECT * FROM skills WHERE id=?", (sid,))
        return self._decode(row) if row else None

    def get_approved(self, name: str) -> dict | None:
        row = self.db.one("SELECT * FROM skills WHERE name=? AND status='approved' ORDER BY version DESC LIMIT 1",
                          (name,))
        return self._decode(row) if row else None

    def list(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self.db.all("SELECT * FROM skills WHERE status=? ORDER BY created_at DESC", (status,))
        else:
            rows = self.db.all("SELECT * FROM skills ORDER BY created_at DESC")
        return [self._decode(r) for r in rows]

    def find_relevant(self, text: str, limit: int = 5) -> list[dict]:
        """Rank approved skills by keyword overlap with text (deterministic)."""
        words = set(re.findall(r"[a-z0-9]+", text.lower())) - {"the", "and", "a", "an", "of", "from", "to", "for"}
        scored = []
        for s in self.list("approved"):
            hay = set(re.findall(r"[a-z0-9]+", " ".join(
                [s["name"].replace("_", " "), s["description"], " ".join(s["capabilities"])]).lower()))
            score = len(words & hay)
            if score >= 2:
                scored.append((score, s))
        scored.sort(key=lambda x: -x[0])
        return [s for _, s in scored[:limit]]

    def record_use(self, name: str, ok: bool) -> None:
        self.db.execute(
            "UPDATE skills SET usage_count=usage_count+1, success_count=success_count+? "
            "WHERE name=? AND status='approved'", (1 if ok else 0, name))

    @staticmethod
    def _decode(row: dict) -> dict:
        row = dict(row)
        for k in ("capabilities", "limitations"):
            row[k] = loads(row[k], [])
        row["evidence"] = loads(row["evidence"], {})
        return row
