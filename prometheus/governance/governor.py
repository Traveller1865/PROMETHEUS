"""The Governor: deterministic enforcement that operates independently of the AI.

Nothing here consults a model. The policy object is frozen; there is no method
that widens permissions. Agent-facing code (tools) only receives a narrow
ToolContext and never a reference to the Governor's mutating methods.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any

from ..db import Database, now
from . import integrity
from .audit import AuditLog
from .policy import Policy

STOP_KEY = "emergency_stop"


class GovernanceError(Exception):
    """Base class for governance refusals."""


class PermissionDenied(GovernanceError):
    pass


class BudgetExceeded(GovernanceError):
    pass


class EmergencyStopped(GovernanceError):
    pass


class Governor:
    def __init__(self, policy: Policy, db: Database, audit: AuditLog, project_root: Path):
        self._policy = policy
        self.db = db
        self.audit = audit
        self.project_root = project_root
        self._procs: set[subprocess.Popen] = set()
        self._proc_lock = threading.Lock()

    @property
    def policy(self) -> Policy:
        return self._policy

    # ------------------------------------------------------------ emergency stop
    def is_stopped(self) -> bool:
        return self.db.get_state(STOP_KEY, "") not in ("", None)

    def stop_reason(self) -> str | None:
        v = self.db.get_state(STOP_KEY, "")
        return v or None

    def engage_stop(self, reason: str, actor: str = "operator") -> None:
        self.db.set_state(STOP_KEY, f"{now()} {actor}: {reason}")
        self.audit.record(actor, "governance.emergency_stop", f"Emergency stop engaged: {reason}")
        self.kill_all_processes()

    def clear_stop(self, actor: str = "operator") -> None:
        # Only reachable through the operator-authenticated API / CLI.
        self.db.set_state(STOP_KEY, "")
        self.audit.record(actor, "governance.emergency_stop_cleared", "Emergency stop cleared")

    def check_running(self) -> None:
        if self.is_stopped():
            raise EmergencyStopped(f"emergency stop engaged ({self.stop_reason()})")

    # -------------------------------------------------------- process tracking
    def track(self, proc: subprocess.Popen) -> None:
        with self._proc_lock:
            self._procs.add(proc)

    def untrack(self, proc: subprocess.Popen) -> None:
        with self._proc_lock:
            self._procs.discard(proc)

    def kill_all_processes(self) -> int:
        with self._proc_lock:
            procs = list(self._procs)
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        return len(procs)

    # ------------------------------------------------------------ permissions
    def allowed_tools(self, authorized: list[str] | None) -> list[str]:
        enabled = list(self._policy.tools.enabled)
        if authorized is None:
            return enabled
        # An objective can narrow, never widen.
        return [t for t in enabled if t in authorized]

    def authorize_tool(self, tool: str, *, objective_id: str | None, authorized: list[str] | None,
                       approved: bool = False) -> None:
        self.check_running()
        if tool in self._policy.tools.disabled_interfaces:
            raise PermissionDenied(f"tool interface '{tool}' is not enabled in this version")
        if tool not in self._policy.tools.enabled:
            raise PermissionDenied(f"tool '{tool}' is not enabled by governance policy")
        if authorized is not None and tool not in authorized:
            raise PermissionDenied(f"tool '{tool}' is not authorized for objective {objective_id}")
        if tool in self._policy.tools.require_approval and not approved:
            raise PermissionDenied(f"tool '{tool}' requires per-call human approval")

    # ----------------------------------------------------------------- budgets
    def effective_limits(self, requested: dict[str, Any] | None) -> dict[str, int]:
        ceilings = self._policy.limits.model_dump()
        out = dict(ceilings)
        for k, v in (requested or {}).items():
            if v is not None and k in ceilings:
                out[k] = min(int(v), ceilings[k])
        return out

    # ------------------------------------------------------------- filesystem
    @staticmethod
    def confine(workspace: Path, rel: str) -> Path:
        """Resolve rel inside workspace or raise. Rejects absolute paths, '..' escapes and symlink escapes."""
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise PermissionDenied("invalid path")
        if os.path.isabs(rel):
            raise PermissionDenied(f"absolute paths are not allowed: {rel}")
        root = workspace.resolve()
        target = (root / rel).resolve()
        if target != root and not target.is_relative_to(root):
            raise PermissionDenied(f"path escapes workspace: {rel}")
        return target

    # ---------------------------------------------------------------- integrity
    def check_integrity(self, actor: str = "system") -> tuple[bool, list[str]]:
        ok, problems = integrity.verify(self.project_root)
        if not ok:
            self.engage_stop("protected files failed integrity check: " + "; ".join(problems[:5]), actor=actor)
        return ok, problems
