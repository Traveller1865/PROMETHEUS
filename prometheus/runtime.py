"""Composition root: builds and wires all engines for one PROMETHEUS instance."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .db import Database
from .execution import Approvals, Sandbox, ToolExecutor, builtin_tools, select_sandbox
from .execution.tools import Tool
from .governance import AuditLog, Governor, Policy, load_policy
from .memory import MemoryStore, SkillLibrary
from .models import ModelProvider, make_from_routing, make_provider, validate_routing


@dataclass
class Runtime:
    settings: Settings
    db: Database
    audit: AuditLog
    policy: Policy
    governor: Governor
    memory: MemoryStore
    skills: SkillLibrary
    approvals: Approvals
    tools: dict[str, Tool]
    executor: ToolExecutor
    sandbox: Sandbox | None
    provider: ModelProvider
    integrity_ok: bool
    integrity_problems: list[str]
    storage_report: dict | None = None

    def workspace(self, objective_id: str) -> Path:
        p = self.settings.workspaces_dir / objective_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def load_workflow(self) -> dict:
        return json.loads(Path(self.settings.workflow_path).read_text())

    def set_routing(self, routing: dict, actor: str = "operator") -> None:
        validate_routing(routing)
        self.provider = make_from_routing(routing)
        self.db.set_state("model_routing", json.dumps(routing))
        self.audit.record(actor, "settings.model_changed", f"Model routing set: {json.dumps(routing)[:300]}",
                          data={"routing": routing})

    def set_provider(self, provider: ModelProvider) -> None:
        """Back-compat: set a single provider for all roles."""
        spec = {"provider": provider.name}
        if provider.name == "ollama":
            spec["model"] = provider.model
        self.set_routing({"default": spec})
        self.provider = provider  # keep the exact instance (e.g. a configured or test provider)

    def routing(self) -> dict:
        saved = self.db.get_state("model_routing")
        return json.loads(saved) if saved else {"default": {"provider": self.provider.name, "model": self.provider.model}}

    def sandbox_info(self) -> dict:
        if self.sandbox is None:
            return {"backend": None, "isolation": "NONE AVAILABLE - code execution refused"}
        return {"backend": self.sandbox.name, "isolation": self.sandbox.isolation}


def build_runtime(settings: Settings | None = None, provider: ModelProvider | None = None,
                  housekeeping: bool = True) -> Runtime:
    """housekeeping=False: for a second, read-mostly runtime next to a running server (no startup sweep)."""
    settings = settings or Settings()
    settings.ensure_dirs()
    db = Database(settings.db_path)
    audit = AuditLog(db)
    policy = load_policy(Path(settings.governance_path))
    governor = Governor(policy, db, audit, settings.project_root)
    ok, problems = True, []
    if settings.check_integrity:
        ok, problems = governor.check_integrity(actor="system")
    sandbox = select_sandbox(policy.sandbox, settings.project_root, hidden=[settings.home], tracker=governor)
    if provider is None:
        saved = db.get_state("model_routing")
        if saved:
            provider = make_from_routing(json.loads(saved))
        elif settings.model_routing:
            provider = make_from_routing(settings.model_routing)
        else:
            provider = make_provider(settings.model_provider, ollama_model=settings.ollama_model,
                                     ollama_url=settings.ollama_url)
    memory, skills = MemoryStore(db), SkillLibrary(db)
    approvals = Approvals(db, audit)
    tools = builtin_tools()
    executor = ToolExecutor(db, governor, audit, tools)
    rt = Runtime(settings, db, audit, policy, governor, memory, skills, approvals, tools, executor, sandbox,
                 provider, ok, problems)
    if housekeeping:
        from .governance.storage import housekeeping as _hk
        rt.storage_report = _hk(rt)
    audit.record("system", "system.startup",
                 f"Runtime started (sandbox={rt.sandbox_info()['backend']}, model={provider.name}:{provider.model}, "
                 f"integrity={'ok' if ok else 'FAILED'})")
    return rt
