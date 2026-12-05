import shutil
import subprocess
from pathlib import Path

import pytest

from prometheus.config import PROJECT_ROOT, Settings
from prometheus.execution.sandbox import NamespaceSandbox
from prometheus.objectives import Orchestrator
from prometheus.runtime import build_runtime

HAS_NAMESPACE = NamespaceSandbox.available()
needs_sandbox = pytest.mark.skipif(not HAS_NAMESPACE, reason="namespace sandbox unavailable on this host")


@pytest.fixture
def settings(tmp_path):
    return Settings(home=tmp_path / "home", check_integrity=False)


@pytest.fixture
def rt(settings):
    runtime = build_runtime(settings)
    yield runtime
    runtime.db.close()


@pytest.fixture
def orch(rt):
    return Orchestrator(rt)


@pytest.fixture
def git_project(tmp_path):
    """A disposable git copy of the project, so evolution experiments never touch the real repo."""
    dst = tmp_path / "project"
    shutil.copytree(PROJECT_ROOT, dst, ignore=shutil.ignore_patterns(".git", "var", "__pycache__", ".pytest_cache",
                                                                       "*.egg-info"))
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=test", "-c", "user.email=t@t", "commit", "-qm", "baseline"]):
        subprocess.run(cmd, cwd=dst, check=True, capture_output=True)
    return dst


def approve_all_skills(rt):
    for s in rt.skills.list("proposed"):
        rt.skills.decide(s["id"], True)


@pytest.fixture
def approve_skills():
    return approve_all_skills
