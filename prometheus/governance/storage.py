"""Storage governance (Level 0): disk caps, retention, and recovery of temporary space after restarts.

Directive 003 §3: limits must be enforceable and the system must fail closed. These functions are called by the
runtime at startup (`housekeeping`) and before new work is accepted (`check_capacity`).
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..execution.sandbox import workspace_usage

TERMINAL_OBJECTIVES = ("completed", "failed", "cancelled")
LIVE_EXPERIMENT_TMP = ("tmp", "grader_tmp", "baseline_home", "candidate_home", "tests_junit.xml")


class StorageExceeded(Exception):
    pass


def workspaces_mb(settings) -> float:
    size, _ = workspace_usage(settings.workspaces_dir)
    return size / 2**20


def check_capacity(rt) -> None:
    """Refuse new work when the workspace area is over its cap (fail closed)."""
    cap = rt.policy.storage.max_total_workspaces_mb
    used = workspace_usage(rt.settings.workspaces_dir, stop_bytes=cap * 2**20)[0] / 2**20
    if used > cap:
        rt.audit.record("system", "storage.refused", f"Workspace storage {used:.0f} MB exceeds cap {cap} MB")
        raise StorageExceeded(f"workspace storage {used:.0f} MB exceeds max_total_workspaces_mb {cap}; "
                              "delete finished workspaces or raise the cap in config/governance.toml")


def _age_days(p: Path) -> float:
    try:
        return (time.time() - p.stat().st_mtime) / 86400
    except OSError:
        return 0.0


def housekeeping(rt) -> dict:
    """Run at startup. Nothing is evaluating yet, so every evaluation scratch area is stale."""
    s, pol = rt.settings, rt.policy.storage
    report = {"experiments_interrupted": [], "scratch_removed": 0, "workspaces_removed": 0, "logs_removed": 0}

    # 1. Evaluations interrupted by a restart: mark them and release their scratch space.
    for row in rt.db.all("SELECT id FROM experiments WHERE status='running'"):
        rt.db.execute("UPDATE experiments SET status='error', error=? WHERE id=?",
                      ("interrupted by a restart; evaluation must be started again", row["id"]))
        report["experiments_interrupted"].append(row["id"])
    if s.experiments_dir.is_dir():
        for exp in s.experiments_dir.iterdir():
            if not exp.is_dir() or exp.is_symlink():
                continue
            for name in LIVE_EXPERIMENT_TMP:
                t = exp / name
                if t.is_symlink() or t.is_file():
                    t.unlink(missing_ok=True)
                    report["scratch_removed"] += 1
                elif t.is_dir():
                    shutil.rmtree(t, ignore_errors=True)
                    report["scratch_removed"] += 1
    if s.workspaces_dir.is_dir():
        for gt in [s.workspaces_dir / "grader_tmp", *s.workspaces_dir.glob("grader-*")]:
            if gt.is_dir() and not gt.is_symlink():
                shutil.rmtree(gt, ignore_errors=True)
                report["scratch_removed"] += 1

    # 2. Workspace retention for finished objectives (0 = keep).
    if pol.workspace_retention_days > 0:
        q = "SELECT id FROM objectives WHERE status IN (%s)" % ",".join("?" * len(TERMINAL_OBJECTIVES))
        for row in rt.db.all(q, TERMINAL_OBJECTIVES):
            ws = s.workspaces_dir / row["id"]
            if ws.is_dir() and not ws.is_symlink() and _age_days(ws) > pol.workspace_retention_days:
                shutil.rmtree(ws, ignore_errors=True)
                report["workspaces_removed"] += 1

    # 3. Server log retention (the audit log and experience records are evidence and are not deleted).
    logs = s.home / "logs"
    if logs.is_dir():
        for f in list(logs.glob("*.log")):  # size rotation: the active file is renamed, a new one is started
            if f.is_file() and not f.is_symlink() and f.stat().st_size > pol.max_log_mb * 2**20:
                f.rename(f.with_name(f"{f.name}.{time.strftime('%Y%m%d%H%M%S')}"))
                report["logs_rotated"] = report.get("logs_rotated", 0) + 1
        for f in logs.iterdir():
            if f.is_file() and not f.is_symlink() and _age_days(f) > pol.log_retention_days:
                f.unlink(missing_ok=True)
                report["logs_removed"] += 1
    if any(report.values()):
        rt.audit.record("system", "storage.housekeeping", "Startup storage housekeeping", data=report)
    return report
