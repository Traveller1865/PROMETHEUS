"""Mission Control backend (FastAPI).

Security model (single local operator):
  * Binds to 127.0.0.1 by default.
  * All state-changing endpoints require the operator token (X-Operator-Token),
    generated at first start into <home>/operator.token (mode 600). Sandboxed code
    has no network and cannot see the data directory.
  * There is NO endpoint that changes governance policy. Loosening permissions means a
    human editing config/governance.toml and re-sealing. Emergency stop needs no token
    (stopping is always safe); clearing it does.
"""

from __future__ import annotations

import os
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..config import Settings
from ..db import loads
from ..evaluation import system_metrics
from ..evolution import EvolutionEngine, EvolutionError
from ..governance.storage import StorageExceeded, workspaces_mb
from ..governance import Governor, GovernanceError
from ..models import make_provider
from ..objectives import Orchestrator
from ..runtime import build_runtime
from ..schemas import ObjectiveCreate
from .worker import Worker

STATIC = Path(__file__).parent / "static"


def load_or_create_token(path: Path) -> str:
    if path.exists():
        return path.read_text().strip()
    token = secrets.token_urlsafe(24)
    path.write_text(token)
    os.chmod(path, 0o600)
    return token


class ActionBody(BaseModel):
    guidance: str | None = None


class DecisionBody(BaseModel):
    note: str = ""


class StopBody(BaseModel):
    reason: str = "operator emergency stop"


class ModelBody(BaseModel):
    provider: str
    model: str | None = None


class RoutingBody(BaseModel):
    routing: dict[str, Any]


class PatchBody(BaseModel):
    title: str
    rationale: str
    diff: str


class EvaluateBody(BaseModel):
    test_paths: list[str] | None = None


class PreferenceBody(BaseModel):
    content: str


class ValidationBody(BaseModel):
    status: str


def create_app(settings: Settings | None = None, start_worker: bool = True, provider=None) -> FastAPI:
    settings = settings or Settings()
    rt = build_runtime(settings, provider=provider)
    orch = Orchestrator(rt)
    recovered = orch.recover()
    token = load_or_create_token(settings.token_path)
    worker = Worker(orch)
    evo = EvolutionEngine(rt)
    evo_lock = threading.Lock()
    @asynccontextmanager
    async def lifespan(_app):
        if start_worker:
            worker.start()
        yield
        worker.stop()

    app = FastAPI(title="PROMETHEUS Mission Control", version=__version__, lifespan=lifespan)
    app.state.rt, app.state.orch, app.state.worker, app.state.token = rt, orch, worker, token

    def operator(x_operator_token: str | None = Header(default=None)) -> str:
        if not x_operator_token or not secrets.compare_digest(x_operator_token, token):
            raise HTTPException(401, "operator token required (see <PROMETHEUS_HOME>/operator.token)")
        return "operator"

    def obj_or_404(oid: str) -> dict:
        obj = orch.store.get(oid)
        if not obj:
            raise HTTPException(404, "objective not found")
        return obj

    # ------------------------------------------------------------------ UI
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # --------------------------------------------------------------- status
    @app.get("/api/status")
    def status():
        ok, problems = rt.integrity_ok, rt.integrity_problems
        return {"version": __version__, "emergency_stop": rt.governor.stop_reason(), "worker_alive": worker.alive,
                "sandbox": rt.sandbox_info(), "model": rt.provider.describe(),
                "integrity": {"ok_at_startup": ok, "problems": problems}, "recovered_at_startup": recovered,
                "pending_approvals": len(rt.approvals.list("pending")),
                "storage": {"workspaces_mb": round(workspaces_mb(rt.settings), 1),
                            "cap_mb": rt.policy.storage.max_total_workspaces_mb,
                            "startup_housekeeping": rt.storage_report}}

    # ----------------------------------------------------------- objectives
    @app.get("/api/objectives")
    def list_objectives():
        return [{k: o[k] for k in ("id", "title", "status", "status_reason", "phase", "priority", "created_at",
                                   "updated_at", "counters")} for o in orch.store.list()]

    @app.post("/api/objectives")
    def create_objective(spec: ObjectiveCreate, actor: str = Depends(operator)):
        try:
            return {"id": orch.submit(spec, actor)}
        except GovernanceError as exc:
            raise HTTPException(400, str(exc))
        except StorageExceeded as exc:
            raise HTTPException(507, str(exc))

    @app.get("/api/objectives/{oid}")
    def get_objective(oid: str):
        obj = obj_or_404(oid)
        obj["tasks"] = orch.store.tasks(oid)
        obj["artifacts"] = rt.db.all("SELECT path, sha256, size, created_at FROM artifacts WHERE objective_id=? "
                                     "ORDER BY created_at", (oid,))
        obj["timeline"] = [_audit_row(e) for e in rt.audit.entries(oid, limit=300)]
        obj["model_calls"] = rt.db.all("SELECT purpose, provider, model, prompt_tokens, completion_tokens, latency_ms, "
                                       "ok, created_at FROM model_calls WHERE objective_id=? ORDER BY created_at", (oid,))
        obj["tool_executions"] = rt.db.all("SELECT id, task_id, attempt, tool, status, ok, error, duration_ms, "
                                           "started_at FROM tool_executions WHERE objective_id=? ORDER BY started_at",
                                           (oid,))
        obj["limits"] = rt.governor.effective_limits(obj["budget"])
        return obj

    @app.post("/api/objectives/{oid}/{action}")
    def objective_action(oid: str, action: str, body: ActionBody | None = None, actor: str = Depends(operator)):
        obj_or_404(oid)
        try:
            if action == "start":
                orch.start(oid, actor)
            elif action == "pause":
                orch.pause(oid, actor)
            elif action == "resume":
                orch.resume(oid, actor, guidance=(body.guidance if body else None))
            elif action == "cancel":
                orch.cancel(oid, actor)
            else:
                raise HTTPException(404, f"unknown action {action}")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return orch.store.get(oid)

    @app.get("/api/objectives/{oid}/artifacts/{path:path}", response_class=PlainTextResponse)
    def read_artifact(oid: str, path: str):
        obj_or_404(oid)
        try:
            p = Governor.confine(rt.workspace(oid), path)
        except GovernanceError as exc:
            raise HTTPException(400, str(exc))
        if not p.is_file():
            raise HTTPException(404, "artifact not found")
        return p.read_text(errors="replace")[:500_000]

    # ---------------------------------------------------------------- audit
    @app.get("/api/audit")
    def audit(objective_id: str | None = None, limit: int = 200):
        return [_audit_row(e) for e in rt.audit.entries(objective_id, limit=min(limit, 1000))]

    @app.get("/api/audit/verify")
    def audit_verify():
        ok, bad = rt.audit.verify()
        return {"ok": ok, "first_bad_seq": bad}

    # --------------------------------------------------------------- memory
    @app.get("/api/memory")
    def memory(kind: str | None = None, q: str | None = None, limit: int = 100):
        if q:
            return rt.memory.search(q, kinds=[kind] if kind else None, limit=min(limit, 100))
        return rt.memory.list(kind, limit=min(limit, 500))

    @app.post("/api/memory/preferences")
    def add_preference(body: PreferenceBody, actor: str = Depends(operator)):
        mid = rt.memory.add("preference", body.content[:80], body.content, source="operator", trust="operator",
                            validation_status="validated", tags=["preference"])
        rt.audit.record(actor, "memory.preference_added", f"Preference added: {body.content[:120]}")
        return rt.memory.get(mid)

    @app.post("/api/memory/{mid}/validation")
    def validate_memory(mid: str, body: ValidationBody, actor: str = Depends(operator)):
        if not rt.memory.get(mid):
            raise HTTPException(404, "memory not found")
        try:
            rt.memory.set_validation(mid, body.status)
        except ValueError:
            raise HTTPException(400, "status must be unvalidated|validated|rejected")
        rt.audit.record(actor, "memory.validation", f"Memory {mid} marked {body.status}")
        return rt.memory.get(mid)

    # --------------------------------------------------------------- skills
    @app.get("/api/skills")
    def skills():
        return rt.skills.list()

    @app.post("/api/skills/{sid}/{decision}")
    def decide_skill(sid: str, decision: str, body: DecisionBody | None = None, actor: str = Depends(operator)):
        if decision not in ("approve", "reject"):
            raise HTTPException(404, "unknown decision")
        skill = rt.skills.get(sid)
        if not skill:
            raise HTTPException(404, "skill not found")
        if skill["status"] != "proposed":
            raise HTTPException(409, f"skill is {skill['status']}")
        appr = rt.approvals.for_ref(sid)
        if appr and appr["status"] == "pending":
            rt.approvals.decide(appr["id"], decision == "approve", body.note if body else "")
        skill = rt.skills.decide(sid, decision == "approve")
        if decision == "approve":
            rt.memory.add("procedural", f"Skill {skill['name']} v{skill['version']}",
                          f"{skill['description']}. Usage: {skill['usage']}", source="operator-approved skill",
                          trust="verified", validation_status="validated", objective_id=skill["objective_id"],
                          tags=["skill", skill["name"]] + skill["capabilities"])
        return skill

    @app.get("/api/approvals")
    def approvals(status: str | None = None):
        return rt.approvals.list(status)

    # ------------------------------------------------------------ evolution
    @app.get("/api/evolution/experiments")
    def experiments():
        return evo.list()

    @app.post("/api/evolution/analyze")
    def analyze(actor: str = Depends(operator)):
        try:
            return evo.analyze()
        except EvolutionError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/evolution/experiments")
    def start_experiment(actor: str = Depends(operator)):
        if not evo_lock.acquire(blocking=False):
            raise HTTPException(409, "an experiment is already running")

        def job():
            try:
                evo.run_experiment()
            except Exception as exc:
                rt.audit.record("system", "evolution.error", f"Experiment failed to start: {exc}"[:200])
            finally:
                evo_lock.release()
        threading.Thread(target=job, daemon=True).start()
        return {"started": True}

    @app.post("/api/evolution/experiments/{exp_id}/{decision}")
    def decide_experiment(exp_id: str, decision: str, body: DecisionBody | None = None,
                          actor: str = Depends(operator)):
        try:
            if decision in ("approve", "reject"):
                return evo.decide(exp_id, decision == "approve", body.note if body else "")
            if decision == "rollback":
                return evo.rollback(exp_id)
        except EvolutionError as exc:
            raise HTTPException(409, str(exc))
        raise HTTPException(404, "unknown decision")

    @app.get("/api/evolution/hypotheses")
    def evo_hypotheses():
        from ..evolution.observe import hypotheses, recurring_failures
        return {"recurring_failures": recurring_failures(rt), "hypotheses": hypotheses(rt)}

    @app.post("/api/evolution/patches")
    def submit_patch(body: PatchBody, actor: str = Depends(operator)):
        try:
            return evo.submit_patch(body.title, body.rationale, body.diff, proposed_by="operator")
        except EvolutionError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/evolution/patches/{exp_id}/evaluate")
    def evaluate_patch(exp_id: str, body: EvaluateBody | None = None, actor: str = Depends(operator)):
        if not evo_lock.acquire(blocking=False):
            raise HTTPException(409, "an experiment is already running")

        def job():
            try:
                evo.evaluate_patch(exp_id, body.test_paths if body else None, actor="operator")
            finally:
                evo_lock.release()
        threading.Thread(target=job, daemon=True).start()
        return {"started": True}

    # ------------------------------------------------------- capabilities
    @app.get("/api/capabilities")
    def capabilities():
        from ..capabilities import build_registry
        return build_registry(rt)

    @app.get("/api/experiences")
    def experiences(limit: int = 50):
        from ..learning import list_records
        return list_records(rt, limit)

    # -------------------------------------------------------------- metrics
    @app.get("/api/metrics")
    def metrics():
        return system_metrics(rt.db)

    # ------------------------------------------------------------- settings
    @app.get("/api/settings")
    def get_settings():
        return {"model": rt.provider.describe(), "providers": ["mock", "ollama"],
                "governance": rt.policy.model_dump(), "sandbox": rt.sandbox_info(),
                "governance_editable_via_api": False,
                "tools": [t.spec() | {"enabled": t.name in rt.policy.tools.enabled} for t in rt.tools.values()],
                "workflow": {k: v for k, v in rt.load_workflow().items() if k != "prompts"}}

    @app.post("/api/settings/model")
    def set_model(body: ModelBody, actor: str = Depends(operator)):
        try:
            rt.set_provider(make_provider(body.provider, ollama_model=body.model or settings.ollama_model,
                                          ollama_url=settings.ollama_url))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return rt.provider.describe()

    @app.get("/api/settings/model-routing")
    def get_routing():
        return {"routing": rt.routing(), "resolved": rt.provider.describe()}

    @app.post("/api/settings/model-routing")
    def set_routing(body: RoutingBody, actor: str = Depends(operator)):
        try:
            rt.set_routing(body.routing, actor=actor)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"routing": rt.routing(), "resolved": rt.provider.describe()}

    @app.get("/api/hardware")
    def hardware():
        from ..models.hardware import assess, recommend
        info = assess()
        return {"hardware": info, "recommendation": recommend(info)}

    @app.post("/api/emergency-stop")
    def emergency_stop(body: StopBody | None = None):
        reason = body.reason if body else "operator emergency stop"
        rt.governor.engage_stop(reason, actor="operator")
        for o in orch.store.list("active"):
            orch.store.update(o["id"], status="paused", status_reason=f"emergency stop: {reason}")
        return {"stopped": True, "reason": rt.governor.stop_reason()}

    @app.post("/api/emergency-stop/clear")
    def clear_stop(actor: str = Depends(operator)):
        if settings.check_integrity:
            ok, problems = rt.governor.check_integrity(actor="operator")
            if not ok:
                raise HTTPException(409, f"integrity check failed; cannot clear: {problems[:5]}")
        rt.governor.clear_stop(actor)
        return {"stopped": False}

    return app


def _audit_row(e: dict) -> dict[str, Any]:
    return {"seq": e["seq"], "ts": e["ts"], "actor": e["actor"], "event": e["event"], "summary": e["summary"],
            "objective_id": e["objective_id"], "task_id": e["task_id"], "data": loads(e["data"], {})}
