"""Persistent objectives and tasks."""

from __future__ import annotations

from typing import Any

from ..db import Database, dumps, loads, new_id, now
from ..schemas import Counters, ObjectiveCreate, ObjectiveStatus, Phase, PlannedTask, TaskStatus

JSON_FIELDS = ("success_criteria", "constraints", "authorized_capabilities", "budget", "dependencies", "inputs",
               "analysis", "plan", "workflow", "counters", "evaluation", "lessons")


class ObjectiveStore:
    def __init__(self, db: Database):
        self.db = db

    def create(self, spec: ObjectiveCreate, workflow: dict) -> str:
        oid = new_id("obj")
        ts = now()
        title = spec.title or (spec.description[:80] + ("..." if len(spec.description) > 80 else ""))
        self.db.execute(
            "INSERT INTO objectives(id,title,description,success_criteria,constraints,priority,authorized_capabilities,"
            "budget,dependencies,inputs,status,phase,workflow,counters,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, title, spec.description, dumps(spec.success_criteria), dumps(spec.constraints), spec.priority,
             dumps(spec.authorized_capabilities), dumps(spec.budget.model_dump()), dumps(spec.dependencies),
             dumps(sorted(spec.inputs)), ObjectiveStatus.pending.value, Phase.understand.value,
             dumps({"name": workflow.get("name"), "version": workflow.get("version")}),
             dumps(Counters().model_dump()), ts, ts))
        return oid

    def get(self, oid: str) -> dict | None:
        row = self.db.one("SELECT * FROM objectives WHERE id=?", (oid,))
        return self._decode(row) if row else None

    def list(self, status: str | None = None, limit: int = 200) -> list[dict]:
        if status:
            rows = self.db.all("SELECT * FROM objectives WHERE status=? ORDER BY created_at DESC LIMIT ?", (status, limit))
        else:
            rows = self.db.all("SELECT * FROM objectives ORDER BY created_at DESC LIMIT ?", (limit,))
        return [self._decode(r) for r in rows]

    def runnable(self) -> list[dict]:
        rows = self.db.all("SELECT * FROM objectives WHERE status='active' ORDER BY priority DESC, created_at ASC")
        out = []
        for r in map(self._decode, rows):
            deps = [self.get(d) for d in r["dependencies"]]
            if all(d and d["status"] == ObjectiveStatus.completed.value for d in deps):
                out.append(r)
        return out

    def update(self, oid: str, **fields: Any) -> None:
        if not fields:
            return
        cols, vals = [], []
        for k, v in fields.items():
            cols.append(f"{k}=?")
            vals.append(dumps(v) if k in JSON_FIELDS else (v.value if hasattr(v, "value") else v))
        cols.append("updated_at=?")
        vals += [now(), oid]
        self.db.execute(f"UPDATE objectives SET {', '.join(cols)} WHERE id=?", vals)

    def counters(self, oid: str) -> Counters:
        return Counters(**self.get(oid)["counters"])

    # ------------------------------------------------------------------ tasks
    def add_tasks(self, oid: str, plan_version: int, tasks: list[PlannedTask]) -> None:
        with self.db.transaction():
            self.db.execute("UPDATE tasks SET status=? WHERE objective_id=? AND status IN ('pending','failed')",
                            (TaskStatus.superseded.value, oid))
            for i, t in enumerate(tasks):
                self.db.execute(
                    "INSERT INTO tasks(id,objective_id,plan_version,seq,key,description,tool,args,depends_on,critical,status)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (new_id("task"), oid, plan_version, i, t.key, t.description, t.tool, dumps(t.args),
                     dumps(t.depends_on), 1 if t.critical else 0, TaskStatus.pending.value))

    def tasks(self, oid: str, plan_version: int | None = None) -> list[dict]:
        if plan_version is None:
            rows = self.db.all("SELECT * FROM tasks WHERE objective_id=? ORDER BY plan_version, seq", (oid,))
        else:
            rows = self.db.all("SELECT * FROM tasks WHERE objective_id=? AND plan_version=? ORDER BY seq",
                               (oid, plan_version))
        return [self._decode_task(r) for r in rows]

    def task(self, tid: str) -> dict | None:
        row = self.db.one("SELECT * FROM tasks WHERE id=?", (tid,))
        return self._decode_task(row) if row else None

    def update_task(self, tid: str, **fields: Any) -> None:
        cols, vals = [], []
        for k, v in fields.items():
            cols.append(f"{k}=?")
            vals.append(dumps(v) if k in ("args", "result", "depends_on") else (v.value if hasattr(v, "value") else v))
        vals.append(tid)
        self.db.execute(f"UPDATE tasks SET {', '.join(cols)} WHERE id=?", vals)

    @staticmethod
    def _decode(row: dict) -> dict:
        row = dict(row)
        for k in JSON_FIELDS:
            row[k] = loads(row.get(k))
        return row

    @staticmethod
    def _decode_task(row: dict) -> dict:
        row = dict(row)
        row["args"] = loads(row["args"], {})
        row["depends_on"] = loads(row["depends_on"], [])
        row["result"] = loads(row["result"])
        row["critical"] = bool(row["critical"])
        return row
