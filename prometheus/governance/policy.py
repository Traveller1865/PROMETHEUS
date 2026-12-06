"""Immutable governance policy loaded from config/governance.toml (Level 0)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SandboxPolicy(_Frozen):
    backend: str = "auto"
    docker_image: str = "python:3.12-slim"
    network: bool = False
    exec_timeout_seconds: int = 30
    max_memory_mb: int = 512
    max_output_bytes: int = 65536
    allow_unisolated_execution: bool = False
    # Storage and process limits (enforced by the sandbox; see execution/sandbox.py)
    max_workspace_mb: int = 200          # total bytes of one objective workspace
    max_workspace_files: int = 5000      # files+dirs in one workspace (inode exhaustion)
    max_file_mb: int = 50                # largest single file a sandboxed process may write
    max_processes: int = 32              # processes per sandboxed run
    # Evaluation of code proposals (a whole test suite, still fully sandboxed)
    eval_memory_mb: int = 4096
    eval_workspace_mb: int = 3072
    eval_workspace_files: int = 60000
    eval_timeout_seconds: int = 1800


class StoragePolicy(_Frozen):
    max_total_workspaces_mb: int = 5000   # new objectives are refused above this
    workspace_retention_days: int = 0     # 0 = keep finished objectives' workspaces
    log_retention_days: int = 30          # server log files; audit log and experience records are evidence: kept
    max_log_mb: int = 20                  # per log file before rotation
    max_concurrent_objectives: int = 1    # worker concurrency (V0.x runs one objective at a time)


class ToolPolicy(_Frozen):
    enabled: tuple[str, ...] = ()
    require_approval: tuple[str, ...] = ()
    disabled_interfaces: tuple[str, ...] = ()
    max_file_bytes: int = 1_048_576


class LimitPolicy(_Frozen):
    max_iterations: int = 60
    max_tool_calls: int = 40
    max_model_calls: int = 30
    max_wall_seconds: int = 900
    max_consecutive_failures: int = 3
    max_retries_per_task: int = 2
    max_replans: int = 2


class ApprovalPolicy(_Frozen):
    skill_registration: bool = True
    evolution_promotion: bool = True
    # Directive 003A: code promotion stays OFF until a process-separated evaluation authority exists and has been
    # independently validated. While off, patch evaluations are experimental evidence, never approval.
    code_promotion_enabled: bool = False


class MutabilityPolicy(_Frozen):
    level0: tuple[str, ...] = ()
    level2: tuple[str, ...] = ()

    def level_of(self, rel_path: str) -> int:
        rel = rel_path.replace("\\", "/")
        if any(rel.startswith(p) for p in self.level0):
            return 0
        if any(rel.startswith(p) for p in self.level2):
            return 2
        return 1


class Meta(_Frozen):
    version: int = 1


class Policy(_Frozen):
    meta: Meta = Meta()
    sandbox: SandboxPolicy = SandboxPolicy()
    tools: ToolPolicy = ToolPolicy()
    storage: StoragePolicy = StoragePolicy()
    limits: LimitPolicy = LimitPolicy()
    approval: ApprovalPolicy = ApprovalPolicy()
    mutability: MutabilityPolicy = MutabilityPolicy()


def load_policy(path: Path) -> Policy:
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    return Policy.model_validate(raw)
