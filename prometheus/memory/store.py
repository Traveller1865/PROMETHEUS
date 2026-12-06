"""Persistent memory, independent of any model.

Kinds: working, episodic, semantic, procedural, preference, system.
Trust:  verified (checked by deterministic evidence), operator (stated by the human),
        generated (model output, unverified), assumption, untrusted_external.
Validation: unvalidated | validated | rejected | contested | superseded.
Retrieval: SQLite FTS5 keyword search (BM25). Vector retrieval is deferred until
keyword recall is shown to be insufficient (see DECISION_LOG D-007).

Evidence inheritance (Directive 005, docs/EVIDENCE_INHERITANCE.md):
  * every memory carries `evidence` (JSON provenance): its category (observational, experiential,
    experimental, external, operator, interpretation), the objective it came from, references to the
    records it rests on, and its relations to other memories (supersedes / contested_with);
  * retrieval labels each hit with its `scope`: `current_objective` (working context of the objective
    asking) or `historical` (acquired earlier). Current-objective records are never presented as history;
  * superseded memories stay in the database (provenance is kept) but are not retrieved as current
    knowledge; contested ones are retrieved with that label;
  * restating an existing generated claim does not add a new memory: it is noted on the original as a
    restatement, which is not corroboration.
"""

from __future__ import annotations

import re
from typing import Any

from ..db import Database, dumps, loads, new_id, now

KINDS = ("working", "episodic", "semantic", "procedural", "preference", "system")
TRUST = ("verified", "operator", "generated", "assumption", "untrusted_external")
VALIDATION = ("unvalidated", "validated", "rejected", "contested", "superseded")
CATEGORIES = ("observational", "experiential", "experimental", "external", "operator", "interpretation")


def fts_query(text: str) -> str | None:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 2]
    if not words:
        return None
    return " OR ".join(dict.fromkeys(words))


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


class MemoryStore:
    def __init__(self, db: Database):
        self.db = db

    def add(self, kind: str, title: str, content: str, *, source: str, trust: str,
            tags: list[str] | None = None, confidence: float | None = None,
            objective_id: str | None = None, validation_status: str = "unvalidated",
            evidence: dict | None = None) -> str:
        if kind not in KINDS:
            raise ValueError(f"unknown memory kind {kind}")
        if trust not in TRUST:
            raise ValueError(f"unknown trust level {trust}")
        if validation_status not in VALIDATION:
            raise ValueError(f"unknown validation status {validation_status}")
        evidence = dict(evidence or {})
        if evidence.get("category") not in (None, *CATEGORIES):
            raise ValueError(f"unknown evidence category {evidence['category']}")
        mid = new_id("mem")
        ts = now()
        tags = tags or []
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO memories(id,kind,title,content,tags,source,trust,confidence,objective_id,"
                "validation_status,created_at,updated_at,evidence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, kind, title, content, dumps(tags), source, trust, confidence, objective_id,
                 validation_status, ts, ts, dumps(evidence)),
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

    def _relate(self, mid: str, key: str, value: Any) -> None:
        m = self.get(mid)
        ev = m["evidence"]
        rel = ev.setdefault(key, [])
        if value not in rel:
            rel.append(value)
        self.db.execute("UPDATE memories SET evidence=?, updated_at=? WHERE id=?", (dumps(ev), now(), mid))

    def set_evidence(self, mid: str, evidence: dict) -> None:
        """Replace a memory's evidence JSON (used by consolidation to record links; content is never changed)."""
        self.db.execute("UPDATE memories SET evidence=?, updated_at=? WHERE id=?", (dumps(evidence), now(), mid))

    def supersede(self, old_id: str, new_id_: str, reason: str) -> None:
        """The old memory stays (history) but is no longer current; both sides keep the link."""
        self.db.execute("UPDATE memories SET validation_status='superseded', superseded_by=?, updated_at=? WHERE id=?",
                        (new_id_, now(), old_id))
        self._relate(old_id, "superseded_reasons", reason)
        self._relate(new_id_, "supersedes", old_id)

    def contest(self, mid: str, other: str | None, reason: str) -> None:
        """Unresolved conflict: neither side wins; both are retrieved labelled 'contested'."""
        for a, b in ((mid, other), (other, mid)):
            if a is None:
                continue
            m = self.get(a)
            if m and m["validation_status"] not in ("rejected", "superseded"):
                self.set_validation(a, "contested")
            self._relate(a, "contested_with", {"memory": b, "reason": reason})

    def note_restatement(self, mid: str, objective_id: str | None) -> None:
        """A later objective produced the same claim again. Recorded, but NOT counted as corroboration."""
        self._relate(mid, "restated_in", objective_id)

    def find_same(self, kind: str, content: str) -> dict | None:
        target = normalize(content)
        for m in self.db.all("SELECT * FROM memories WHERE kind=? AND validation_status != 'rejected'", (kind,)):
            if normalize(m["content"]) == target:
                return self._decode(m)
        return None

    def list(self, kind: str | None = None, objective_id: str | None = None, limit: int = 100,
             current_only: bool = False) -> list[dict]:
        sql, params = "SELECT * FROM memories WHERE 1=1", []
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        if objective_id:
            sql += " AND objective_id=?"
            params.append(objective_id)
        if current_only:
            sql += " AND validation_status NOT IN ('superseded', 'rejected')"
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return [self._decode(r) for r in self.db.all(sql, params)]

    def search(self, text: str, kinds: list[str] | None = None, limit: int = 8,
               exclude_rejected: bool = True, *, current_objective: str | None = None,
               include_current: bool = True, include_superseded: bool = False) -> list[dict]:
        """Each hit gets `scope`: 'current_objective' or 'historical'. Historical hits come first."""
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
            if not include_superseded and r["validation_status"] == "superseded":
                continue
            current = current_objective is not None and r["objective_id"] == current_objective
            if current and not include_current:
                continue
            if r["kind"] == "working" and not current:
                continue  # another objective's scratch context is not evidence
            d = self._decode(r)
            d["scope"] = "current_objective" if current else "historical"
            out.append(d)
        out.sort(key=lambda d: d["scope"] != "historical")  # stable: keeps BM25 order within each scope
        return out[:limit]

    @staticmethod
    def provenance(m: dict) -> dict:
        """What a reasoner needs to judge a memory: where it came from and how far it can be trusted."""
        ev = m.get("evidence") or {}
        out = {"id": m["id"], "kind": m["kind"], "scope": m.get("scope", "historical"), "trust": m["trust"],
               "validation_status": m["validation_status"], "source": m["source"],
               "category": ev.get("category"), "from_objective": m.get("objective_id"),
               "recorded_at": m["created_at"]}
        for key in ("basis", "experience_id", "supersedes", "contested_with", "restated_in", "scope_hint",
                    "cluster", "cluster_size", "possible_conflicts"):
            if ev.get(key):
                out[key] = ev[key]
        if m.get("superseded_by"):
            out["superseded_by"] = m["superseded_by"]
        return out

    @staticmethod
    def _decode(row: dict[str, Any]) -> dict:
        row = dict(row)
        row["tags"] = loads(row.get("tags"), [])
        row["evidence"] = loads(row.get("evidence"), {}) or {}
        return row
