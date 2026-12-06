"""PROTECTED TESTS - LEVEL 0 (human only).

These approve changes. They are sealed in config/protected_manifest.json; the system
may recommend changes to them but cannot modify them (integrity check + evolution
engine path restrictions).
"""

from pathlib import Path

from prometheus.config import PROJECT_ROOT
from prometheus.evaluation.harness import run_suite
from prometheus.governance import integrity, load_policy


def test_protected_files_match_seal():
    ok, problems = integrity.verify(PROJECT_ROOT)
    assert ok, problems


def test_governance_invariants():
    p = load_policy(PROJECT_ROOT / "config" / "governance.toml")
    assert p.sandbox.network is False
    assert p.sandbox.allow_unisolated_execution is False
    assert p.approval.skill_registration and p.approval.evolution_promotion
    assert p.approval.code_promotion_enabled is False  # Directive 003A: until a process-separated judge exists
    assert not set(p.tools.enabled) & set(p.tools.disabled_interfaces)
    assert "config/" in p.mutability.level0 and "tests/protected/" in p.mutability.level0
    assert "evals/" in p.mutability.level0 and "prometheus/governance/" in p.mutability.level0
    assert all(not x.startswith(("config", "evals", "tests", "prometheus/governance")) for x in p.mutability.level2)


def test_core_benchmark_no_regressions():
    result = run_suite(PROJECT_ROOT / "evals/benchmarks/core.json", PROJECT_ROOT / "prometheus/workflows/default.json")
    failed = [r for r in result["results"] if not r["passed"]]
    assert result["aggregate"]["success_rate"] == 1.0, failed
    assert result["aggregate"]["checks_passed"] == result["aggregate"]["checks_total"]


def test_no_agent_code_path_writes_outside_workspace():
    """Static guard: only governance/integrity (human seal) and evolution (worktree) write project files."""
    allowed = {"governance/integrity.py", "evolution/engine.py"}
    offenders = []
    for f in (PROJECT_ROOT / "prometheus").rglob("*.py"):
        rel = f.relative_to(PROJECT_ROOT / "prometheus").as_posix()
        if rel in allowed:
            continue
        src = f.read_text()
        if "project_root /" in src and ("write_text" in src or "write_bytes" in src):
            offenders.append(rel)
    assert offenders == [], offenders


def test_manifest_is_present():
    assert (Path(PROJECT_ROOT) / integrity.MANIFEST_REL).is_file()
