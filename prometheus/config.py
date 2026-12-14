"""Runtime paths and operator (non-governance) settings.

Governance lives in config/governance.toml and is handled by prometheus.governance.
This module only knows *where* things are and which model to use.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _routing_from_env() -> dict | None:
    raw = os.environ.get("PROMETHEUS_MODEL_ROUTING")
    if not raw:
        return None
    import json
    p = Path(raw)
    return json.loads(p.read_text() if p.is_file() else raw)


@dataclass
class Settings:
    project_root: Path = PROJECT_ROOT
    home: Path = field(default_factory=lambda: Path(os.environ.get("PROMETHEUS_HOME", PROJECT_ROOT / "var")))
    governance_path: Path | None = None
    workflow_path: Path | None = None
    model_provider: str = field(default_factory=lambda: os.environ.get("PROMETHEUS_MODEL_PROVIDER", "mock"))
    ollama_model: str = field(default_factory=lambda: os.environ.get("PROMETHEUS_OLLAMA_MODEL", "llama3.1:8b"))
    ollama_url: str = field(default_factory=lambda: os.environ.get("PROMETHEUS_OLLAMA_URL", "http://127.0.0.1:11434"))
    check_integrity: bool = True
    # Optional per-role routing (see prometheus/models/routing.py). PROMETHEUS_MODEL_ROUTING may hold
    # a JSON string or a path to a JSON file.
    model_routing: dict | None = field(default_factory=lambda: _routing_from_env())

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root).resolve()
        self.home = Path(self.home).resolve()
        if self.governance_path is None:
            self.governance_path = self.project_root / "config" / "governance.toml"
        if self.workflow_path is None:
            # PROMETHEUS_WORKFLOW names a file in prometheus/workflows (e.g. "local") or gives a path.
            name = os.environ.get("PROMETHEUS_WORKFLOW", "default")
            self.workflow_path = Path(name) if name.endswith(".json") else \
                self.project_root / "prometheus" / "workflows" / f"{name}.json"

    @property
    def db_path(self) -> Path:
        return self.home / "prometheus.db"

    @property
    def workspaces_dir(self) -> Path:
        return self.home / "workspaces"

    @property
    def experiments_dir(self) -> Path:
        return self.home / "experiments"

    @property
    def token_path(self) -> Path:
        return self.home / "operator.token"

    def ensure_dirs(self) -> None:
        for p in (self.home, self.workspaces_dir, self.experiments_dir):
            p.mkdir(parents=True, exist_ok=True)
