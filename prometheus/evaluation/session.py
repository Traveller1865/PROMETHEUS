"""Developmental sessions (Directive 003A §5), Level 0.

Runs a session objective, then records the COMPLETE execution history and grades the output independently.
Two modes:
  * server: a running Mission Control executes the objective, so the operator can watch it live; this module
    submits it over the local API, waits, and then reads the database;
  * local: no server running, so the objective is run synchronously in this process.
The result type is always labelled: a mock-provider session is a test of the instrument, not a measurement.
"""

from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ..db import loads
from .curriculum import GradeContext, grade

FIRST_SESSION = "evals/sessions/first_session.json"
TERMINAL = ("completed", "failed", "cancelled", "needs_human")


def _api(url: str, path: str, token: str | None = None, body: dict | None = None, timeout: int = 10) -> dict:
    req = urllib.request.Request(f"{url}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"X-Operator-Token": token}
                                                                                 if token else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def server_running(url: str) -> bool:
    try:
        _api(url, "/api/status", timeout=3)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def history(rt, oid: str) -> dict:
    """Everything recorded about one objective, from the database (complete, not summarized)."""
    q = lambda sql: [dict(r) for r in rt.db.all(sql, (oid,))]  # noqa: E731
    obj = rt.db.one("SELECT * FROM objectives WHERE id=?", (oid,))
    exp = rt.db.one("SELECT record FROM experiences WHERE objective_id=? ORDER BY created_at DESC", (oid,))
    return {"objective": dict(obj) if obj else None,
            "tasks": q("SELECT * FROM tasks WHERE objective_id=? ORDER BY plan_version, seq"),
            "tool_executions": q("SELECT * FROM tool_executions WHERE objective_id=? ORDER BY started_at"),
            "model_calls": q("SELECT * FROM model_calls WHERE objective_id=? ORDER BY created_at"),
            "artifacts": q("SELECT * FROM artifacts WHERE objective_id=? ORDER BY created_at"),
            "audit": q("SELECT * FROM audit_log WHERE objective_id=? ORDER BY seq"),
            "memories": q("SELECT id, kind, title, trust, validation_status, created_at FROM memories "
                          "WHERE objective_id=?"),
            "experience_record": loads(exp["record"], None) if exp else None}


def _environment(rt) -> dict:
    from ..activation import hardware, ollama_info, os_info
    env = {"os": os_info(), "hardware": hardware(), "sandbox": rt.sandbox_info(), "routing": rt.routing()}
    urls = {s.get("base_url", rt.settings.ollama_url) for s in [env["routing"].get("default", {}),
                                                               *env["routing"].get("roles", {}).values()]
            if s.get("provider") == "ollama"}
    env["ollama"] = [ollama_info(u.rstrip("/")) for u in urls]
    return env


def evaluate(rt, oid: str, spec: dict) -> dict:
    obj = rt.db.one("SELECT * FROM objectives WHERE id=?", (oid,))
    ws = rt.settings.workspaces_dir / oid
    gc = GradeContext(rt, oid, rt.sandbox is not None, ws=ws, obj=obj)
    grades = [grade({"kind": "status", "expect": spec["expect_status"]}, gc)] + [grade(g, gc) for g in spec["graders"]]
    return {"grades": grades, "passed": sum(g["ok"] for g in grades), "total": len(grades),
            "independently_verified": all(g["ok"] for g in grades)}


def to_markdown(res: dict) -> str:
    h, e = res["history"], res["evaluation"]
    obj = h["objective"] or {}
    usage = sum(m["prompt_tokens"] + m["completion_tokens"] for m in h["model_calls"])
    lines = [f"# Session: {res['session']}", "", f"- Result type: **{res['result_type']}**",
             f"- When: {res['started_at']} ({res['duration_s']} s); objective `{res['objective_id']}`",
             f"- Model routing: `{json.dumps(res['environment']['routing'])}`",
             f"- Sandbox: {res['environment']['sandbox']['backend']}",
             f"- Final status: **{obj.get('status')}** {obj.get('status_reason') or ''}",
             f"- Model calls: {len(h['model_calls'])} ({usage} tokens); tool calls: {len(h['tool_executions'])}",
             "", f"## Independent evaluation: {e['passed']}/{e['total']} graders passed "
                 f"({'VERIFIED' if e['independently_verified'] else 'NOT verified'})", "",
             "| Grader | Result | Detail |", "|---|---|---|"]
    lines += [f"| {g['kind']} | {'pass' if g['ok'] else 'FAIL'} | {g['detail'].replace('|', '/')} |" for g in e["grades"]]
    lines += ["", "## Tool executions", "", "| Tool | ok | Error |", "|---|---|---|"]
    lines += [f"| {t['tool']} | {t['ok']} | {(t['error'] or '')[:80].replace('|', '/')} |" for t in h["tool_executions"]]
    lines += ["", "Not graded automatically: the quality of the proposed capabilities and learning plan (human review).",
              "Full history: `history.json`; produced files: `workspace/`."]
    return "\n".join(lines) + "\n"


def run_session(settings, spec_path: Path | None = None, server_url: str = "http://127.0.0.1:8765",
                timeout_s: int = 7200, out=print) -> dict:
    from ..runtime import build_runtime
    from ..schemas import ObjectiveCreate
    spec = json.loads(Path(spec_path or Path(settings.project_root, FIRST_SESSION)).read_text())  # read-only
    description = f"{spec['objective']}\n\n{spec['deliverable']}"
    started, t0 = datetime.now(timezone.utc).isoformat(timespec="seconds"), time.monotonic()
    if server_running(server_url):
        token = settings.token_path.read_text().strip()
        oid = _api(server_url, "/api/objectives", token, {"description": description,
                                                         "title": f"Session: {spec['id']}", "start": True})["id"]
        out(f"Submitted to Mission Control as {oid}; watch it at {server_url}/ (waiting up to {timeout_s} s)")
        status = None
        while time.monotonic() - t0 < timeout_s:
            status = _api(server_url, f"/api/objectives/{oid}")["status"]
            if status in TERMINAL:
                break
            time.sleep(5)
        rt = build_runtime(settings, housekeeping=False)
        mode = "server"
    else:
        from ..objectives import Orchestrator
        rt = build_runtime(settings)
        orch = Orchestrator(rt)
        orch.recover()
        oid = orch.submit(ObjectiveCreate(description=description, title=f"Session: {spec['id']}", start=True),
                          actor="operator-cli")
        out(f"Running {oid} in this process (no Mission Control server detected at {server_url})")
        orch.run(oid, max_ticks=2000)
        mode = "local"
    try:
        provider = rt.routing().get("default", {}).get("provider", rt.provider.name)
        res = {"session": spec["id"], "session_version": spec["version"], "objective_id": oid, "mode": mode,
               "result_type": "real model run" if provider == "ollama"
               else f"{provider} (scripted, not a model measurement)",
               "started_at": started, "duration_s": round(time.monotonic() - t0, 1),
               "environment": _environment(rt), "evaluation": evaluate(rt, oid, spec), "history": history(rt, oid)}
        out_dir = settings.home / "sessions" / f"{spec['id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        out_dir.mkdir(parents=True, exist_ok=True)
        ws = settings.workspaces_dir / oid
        if ws.is_dir():
            shutil.copytree(ws, out_dir / "workspace", symlinks=True)
        (out_dir / "history.json").write_text(json.dumps(res, indent=2, default=str))
        (out_dir / "report.md").write_text(to_markdown(res))
        res["output_dir"] = str(out_dir)
        out(to_markdown(res))
        out(f"Saved: {out_dir}")
        return res
    finally:
        rt.db.close()
