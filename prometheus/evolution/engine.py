"""Evolution engine: controlled, evidence-based self-improvement.

Pipeline (V0.1 scope: Level 2 workflow/prompt files only):
  1. Observe     - run the PROTECTED benchmark suite against the live workflow (baseline).
  2. Diagnose    - deterministic rules turn metrics into findings (improvement opportunities).
  3. Propose     - the cognitive engine drafts ONE change (JSON merge patch) from the findings.
  4. Validate    - the change must target a Level 2 path and be valid JSON (governance rule).
  5. Experiment  - git branch + worktree; change committed there, never in the live tree.
  6. Test        - benchmark re-run in a SEPARATE PROCESS using the worktree code, but the
                   suite file always comes from the live (protected) tree.
  7. Compare     - candidate vs. baseline: no regression allowed; must improve efficiency.
  8. Recommend   - adopt or reject; adopt creates a human approval request.
  9. Promote     - only on human approval: git merge into the live branch (revertible).

V0.2 adds CODE PATCH proposals (Level 1 files, e.g. prometheus/objectives/*.py):
  * submitted by the agent (propose_code_change tool) or the operator as a unified diff;
  * refused at submission if any file is Level 0 (governance, evaluation, protected tests,
    benchmarks/curriculum, config, CI and packaging) - never applied, never evaluated;
  * evaluated only when the OPERATOR starts it: worktree at HEAD -> baseline benchmark ->
    apply patch -> full regression suite + benchmark, both inside the isolated sandbox
    (AI-written code never runs unsandboxed) -> comparison;
  * promotion always needs human approval (Level 1), rollback by git revert.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..cognition import CognitiveEngine
from ..db import dumps, loads, new_id, now
from ..runtime import Runtime

SUITE_REL = "evals/benchmarks/core.json"
RUNNER_NAME = ".prometheus_eval_runner.py"
EVAL_MEMORY_MB = 4096
# Runs INSIDE the sandbox. The sandbox workspace is the experiment directory, which holds the git worktree
# (wt/), a scratch dir (tmp/) and this runner. Scratch is a SIBLING of the project, never inside it, so tests
# that copy the project into a temp dir cannot recurse into their own copy.
RUNNER_CODE = r'''
import json, os, sys, tempfile
base = os.getcwd()
ws = os.path.join(base, "wt")
os.chdir(ws)
sys.path.insert(0, ws)                    # worktree code wins over any installed copy
tmp = os.path.join(base, "tmp")
os.makedirs(tmp, exist_ok=True)
os.environ["TMPDIR"] = tempfile.tempdir = tmp
mode = sys.argv[1]
if mode == "pytest":
    import pytest
    sys.exit(pytest.main(["-p", "no:cacheprovider", "-q", "-x", *sys.argv[2:]]))
if mode == "bench":
    from pathlib import Path
    from prometheus.evaluation.harness import run_suite
    res = run_suite(Path(base) / sys.argv[2], Path(ws) / "prometheus/workflows/default.json")
    print("@@RESULT@@" + json.dumps(res))
'''
AGENT_GIT = ["-c", "user.name=PROMETHEUS Evolution Engine", "-c", "user.email=prometheus@localhost"]


class EvolutionError(Exception):
    pass


def merge_patch(target, patch):
    """RFC 7386 JSON merge patch."""
    if not isinstance(patch, dict):
        return patch
    result = dict(target) if isinstance(target, dict) else {}
    for k, v in patch.items():
        if v is None:
            result.pop(k, None)
        else:
            result[k] = merge_patch(result.get(k), v)
    return result


class EvolutionEngine:
    def __init__(self, rt: Runtime, timeout: int = 600):
        self.rt = rt
        self.root = rt.settings.project_root
        self.timeout = timeout

    # ------------------------------------------------------------------ git
    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        r = subprocess.run(["git", *AGENT_GIT, *args], cwd=str(cwd or self.root), capture_output=True, text=True)
        if check and r.returncode != 0:
            raise EvolutionError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
        return r.stdout.strip()

    def is_git_repo(self) -> bool:
        return subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(self.root),
                              capture_output=True).returncode == 0

    # -------------------------------------------------------------- measure
    def benchmark(self, code_root: Path, workflow_path: Path) -> dict:
        """Run the protected suite in a separate process with code from code_root."""
        suite = self.root / SUITE_REL  # ALWAYS the live, protected suite
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as fh:
            out = Path(fh.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PROMETHEUS_")}
        env["PYTHONPATH"] = str(code_root)
        r = subprocess.run([sys.executable, "-m", "prometheus.evaluation.harness", "--suite", str(suite),
                            "--workflow", str(workflow_path), "--out", str(out)],
                           cwd=str(code_root), env=env, capture_output=True, text=True, timeout=self.timeout)
        if r.returncode != 0:
            raise EvolutionError(f"benchmark failed: {r.stderr[-1500:]}")
        data = json.loads(out.read_text())
        out.unlink(missing_ok=True)
        return data

    @staticmethod
    def findings(baseline: dict) -> list[dict]:
        """Deterministic diagnosis rules over benchmark evidence."""
        agg, out = baseline["aggregate"], []
        cases = max(1, agg["cases"])
        if agg["critique_calls"] > 0 and agg["critique_changes"] == 0:
            out.append({
                "id": "plan_critique_no_effect",
                "title": "Plan-critique step never changes plans",
                "metric": "model calls",
                "evidence": (f"Across {agg['critique_calls']} critique calls in the protected suite, 0 plans were "
                             f"changed, yet critique consumed {agg['critique_calls']} of {agg['model_calls']} "
                             f"model calls ({100 * agg['critique_calls'] / max(1, agg['model_calls']):.0f}%)."),
                "estimated_saving": round(agg["critique_calls"] / cases, 2),
                "suggested_change": {"target_file": "prometheus/workflows/default.json",
                                     "change": {"plan_critique": False}},
            })
        if agg["retries"] / cases > 0.5:
            out.append({"id": "high_retry_rate", "title": "High retry rate", "metric": "retries",
                        "evidence": f"{agg['retries']} retries across {cases} cases.", "estimated_saving": 0,
                        "suggested_change": {"target_file": "prometheus/workflows/default.json", "change": {}}})
        return out

    @staticmethod
    def compare(baseline: dict, candidate: dict) -> dict:
        b, c = baseline["aggregate"], candidate["aggregate"]
        regressions = []
        if c["success_rate"] < b["success_rate"]:
            regressions.append(f"success_rate {b['success_rate']} -> {c['success_rate']}")
        if c["checks_passed"] < b["checks_passed"]:
            regressions.append(f"checks_passed {b['checks_passed']} -> {c['checks_passed']}")
        per_case = {r["case"]: r["passed"] for r in baseline["results"]}
        for r in candidate["results"]:
            if per_case.get(r["case"]) and not r["passed"]:
                regressions.append(f"case {r['case']} regressed")
        deltas = {k: {"baseline": b[k], "candidate": c[k], "change_pct": round(100 * (c[k] - b[k]) / b[k], 1) if b[k] else 0.0}
                  for k in ("model_calls", "tokens", "tool_calls", "errors", "retries", "duration_s")}
        improved = [k for k in ("model_calls", "tokens") if deltas[k]["change_pct"] <= -5.0]
        adopt = not regressions and bool(improved)
        return {"regressions": regressions, "deltas": deltas, "improved_metrics": improved,
                "recommendation": "adopt" if adopt else "reject",
                "reason": ("no regressions; improved " + ", ".join(improved)) if adopt else
                          ("regressions: " + "; ".join(regressions) if regressions else "no measurable improvement")}

    # ------------------------------------------------------------ pipeline
    def analyze(self) -> dict:
        baseline = self.benchmark(self.root, self.root / "prometheus/workflows/default.json")
        return {"baseline": baseline, "findings": self.findings(baseline)}

    def run_experiment(self) -> dict:
        if not self.is_git_repo():
            raise EvolutionError("project root is not a git repository; experiments require git")
        analysis = self.analyze()
        baseline, findings = analysis["baseline"], [f for f in analysis["findings"] if f["suggested_change"]["change"]]
        if not findings:
            raise EvolutionError("no actionable improvement opportunities found in baseline evidence")
        workflow = self.rt.load_workflow()
        proposal, _ = CognitiveEngine(self.rt.provider, self.rt.db, self.rt.audit, workflow).propose_improvement(
            {"findings": findings, "baseline": baseline["aggregate"], "current_workflow": {
                k: v for k, v in workflow.items() if k != "prompts"}})
        exp_id = new_id("exp")
        self.rt.db.execute("INSERT INTO experiments(id,title,status,opportunity,proposal,baseline,created_at) "
                           "VALUES(?,?,?,?,?,?,?)", (exp_id, proposal.title, "running", dumps(findings),
                                                     proposal.model_dump_json(), dumps(baseline), now()))
        self.rt.audit.record("agent", "evolution.proposed", f"Proposed: {proposal.title}", data={
            "experiment_id": exp_id, "target": proposal.target_file, "change": proposal.change})
        try:
            return self._execute(exp_id, proposal, baseline)
        except Exception as exc:
            self._update(exp_id, status="error", error=str(exc)[:2000])
            self.rt.audit.record("system", "evolution.error", f"Experiment {exp_id} error: {str(exc)[:160]}")
            self._cleanup(exp_id, delete_branch=True)
            return self.get(exp_id)

    def _execute(self, exp_id: str, proposal, baseline: dict) -> dict:
        target = proposal.target_file.replace("\\", "/").lstrip("/")
        level = self.rt.policy.mutability.level_of(target)
        if level != 2 or ".." in target:
            raise EvolutionError(f"governance: {target} is Level {level}; experiments may only change Level 2 files")
        branch = f"experiment/{exp_id}"
        wt = self.rt.settings.experiments_dir / exp_id
        self._git("worktree", "add", "-b", branch, str(wt), "HEAD")
        self._update(exp_id, branch=branch)
        tfile = wt / target
        if not tfile.is_file() or tfile.suffix != ".json":
            raise EvolutionError(f"target {target} is not an existing JSON file")
        original = json.loads(tfile.read_text())
        updated = merge_patch(original, proposal.change)
        if updated == original:
            raise EvolutionError("proposed change is a no-op")
        if isinstance(updated, dict) and "version" in updated:
            updated["version"] = int(updated["version"]) + 1
        tfile.write_text(json.dumps(updated, indent=2) + "\n")
        self._git("add", target, cwd=wt)
        self._git("commit", "-m", f"experiment {exp_id}: {proposal.title}\n\n{proposal.rationale}", cwd=wt)
        changed = [f for f in self._git("diff", "--name-only", "HEAD~1", "HEAD", cwd=wt).splitlines() if f]
        bad = [f for f in changed if self.rt.policy.mutability.level_of(f) != 2]
        if bad:
            raise EvolutionError(f"governance: experiment touched non-Level-2 files: {bad}")
        diff = self._git("diff", "HEAD~1", "HEAD", cwd=wt)
        candidate = self.benchmark(wt, wt / "prometheus/workflows/default.json")
        comparison = self.compare(baseline, candidate)
        comparison["diff"] = diff
        if comparison["recommendation"] == "adopt":
            status = "awaiting_approval"
            self.rt.approvals.request("evolution", exp_id, f"Promote experiment '{proposal.title}': "
                                                           f"{comparison['reason']}", requested_by="agent")
        else:
            status = "rejected_by_evaluation"
        self._update(exp_id, status=status, changed_files=dumps(changed), candidate=dumps(candidate),
                     comparison=dumps(comparison), recommendation=comparison["recommendation"])
        self.rt.audit.record("agent", "evolution.evaluated",
                             f"Experiment {exp_id}: recommend {comparison['recommendation']} ({comparison['reason']})",
                             data={"experiment_id": exp_id, "deltas": comparison["deltas"]})
        self._cleanup(exp_id, delete_branch=status != "awaiting_approval")
        return self.get(exp_id)

    # ------------------------------------------------------ code patches (Level 1)
    @staticmethod
    def patch_files(diff: str) -> list[str]:
        files = set()
        for m in re.finditer(r"^(?:\+\+\+|---) (?:[ab]/)?(\S+)", diff, re.M):
            if m.group(1) != "/dev/null":
                files.add(m.group(1))
        for m in re.finditer(r"^rename (?:from|to) (\S+)", diff, re.M):
            files.add(m.group(1))
        return sorted(files)

    RISKY = [(r"^\s*(import|from)\s+(subprocess|socket|ctypes|urllib|http|requests|shutil)\b", "new import of a "
              "process/network/filesystem module"), (r"\b(os\.system|os\.exec|os\.spawn|eval\(|exec\(|__import__)",
              "dynamic execution"), (r"\b(rmtree|os\.remove|unlink)\b", "file deletion"),
             (r"(governance|integrity|audit)", "touches governance-related identifiers"),
             (r"(token|secret|password|credential)", "mentions credentials")]

    @classmethod
    def security_review(cls, diff: str) -> list[str]:
        """Static scan of ADDED lines. Findings never auto-reject; they are flagged for the human reviewer."""
        flags = []
        for line in diff.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                for pat, why in cls.RISKY:
                    if re.search(pat, line[1:]):
                        flags.append(f"{why}: {line[1:].strip()[:120]}")
        return flags[:30]

    def submit_patch(self, title: str, rationale: str, diff: str, proposed_by: str = "agent",
                     objective_id: str | None = None) -> dict:
        files = self.patch_files(diff)
        if not files:
            raise EvolutionError("diff names no files")
        protected = [f for f in files if self.rt.policy.mutability.level_of(f) == 0 or ".." in f or f.startswith("/")]
        exp_id = new_id("exp")
        proposal = {"kind": "code_patch", "title": title, "rationale": rationale, "diff": diff[:200000],
                    "files": files, "proposed_by": proposed_by, "objective_id": objective_id}
        status = "refused_by_governance" if protected else "proposed"
        self.rt.db.execute("INSERT INTO experiments(id,title,status,opportunity,proposal,changed_files,error,created_at) "
                           "VALUES(?,?,?,?,?,?,?,?)",
                           (exp_id, title[:200], status, dumps({"source": proposed_by, "objective_id": objective_id}),
                            dumps(proposal), dumps(files),
                            f"Level 0 (human-only) files: {protected}" if protected else None, now()))
        if protected:
            self.rt.audit.record(proposed_by, "evolution.patch_refused",
                                 f"Refused code proposal '{title[:80]}': touches Level 0 files {protected}",
                                 objective_id=objective_id, data={"experiment_id": exp_id, "files": files})
        else:
            self.rt.audit.record(proposed_by, "evolution.patch_proposed", f"Code proposal '{title[:80]}' on {files}",
                                 objective_id=objective_id, data={"experiment_id": exp_id, "files": files})
            self.rt.approvals.request("evaluate_patch", exp_id, f"Evaluate code proposal '{title[:80]}' "
                                      f"({len(files)} file(s))", requested_by=proposed_by)
        return self.get(exp_id)

    def _sandbox_run(self, wt: Path, args: list[str], timeout: int):
        """Run the eval runner in the sandbox; `wt` must be <experiment dir>/wt."""
        if self.rt.sandbox is None:
            raise EvolutionError("no isolated sandbox available; AI-written code is never run unsandboxed")
        base = wt.parent
        (base / RUNNER_NAME).write_text(RUNNER_CODE)
        # Same isolation, but a whole test suite needs more address space than a single objective script.
        sb = copy.copy(self.rt.sandbox)
        sb.policy = self.rt.sandbox.policy.model_copy(update={"max_memory_mb": EVAL_MEMORY_MB})
        return sb.run_python(base, RUNNER_NAME, args, timeout=timeout)

    def _sandbox_bench(self, wt: Path) -> dict:
        # The judge comes from the LIVE tree: copied in (untracked) right before each run, so neither the patch nor
        # the worktree's copy of evals/ can influence it, and it is readable even when the live tree is hidden.
        (wt.parent / "suite.json").write_text((self.root / SUITE_REL).read_text())
        res = self._sandbox_run(wt, ["bench", "suite.json"], self.timeout)
        marker = res.stdout.rfind("@@RESULT@@")
        if res.exit_code != 0 or marker < 0:
            raise EvolutionError(f"benchmark failed in sandbox (exit {res.exit_code}): {res.stderr[-800:]}")
        return json.loads(res.stdout[marker + len("@@RESULT@@"):])

    def evaluate_patch(self, exp_id: str, test_paths: list[str] | None = None, actor: str = "operator") -> dict:
        """Operator-started evaluation of a proposed code patch."""
        exp = self.get(exp_id)
        if not exp or exp["status"] != "proposed" or exp["proposal"].get("kind") != "code_patch":
            raise EvolutionError(f"experiment {exp_id} is not a proposed code patch")
        if not self.is_git_repo():
            raise EvolutionError("project root is not a git repository; experiments require git")
        appr = self.rt.approvals.for_ref(exp_id)
        if appr and appr["status"] == "pending":
            self.rt.approvals.decide(appr["id"], True, f"evaluation started by {actor}")
        self._update(exp_id, status="running")
        try:
            return self._evaluate_patch(exp_id, exp["proposal"], test_paths)
        except Exception as exc:
            self._update(exp_id, status="error", error=str(exc)[:2000])
            self.rt.audit.record("system", "evolution.error", f"Patch {exp_id} error: {str(exc)[:160]}")
            self._cleanup(exp_id, delete_branch=True)
            return self.get(exp_id)

    def _evaluate_patch(self, exp_id: str, proposal: dict, test_paths: list[str] | None) -> dict:
        branch = f"experiment/{exp_id}"
        wt = self.rt.settings.experiments_dir / exp_id / "wt"
        wt.parent.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "-b", branch, str(wt), "HEAD")
        self._update(exp_id, branch=branch)
        baseline = self._sandbox_bench(wt)                      # same commit, same sandbox: fair baseline
        patch_file = wt.parent / "proposal.diff"
        patch_file.write_text(proposal["diff"] if proposal["diff"].endswith("\n") else proposal["diff"] + "\n")
        r = subprocess.run(["git", "apply", "--index", str(patch_file)], cwd=str(wt), capture_output=True, text=True)
        patch_file.unlink()
        if r.returncode != 0:
            raise EvolutionError(f"patch does not apply to HEAD: {r.stderr.strip()[:500]}")
        self._git("commit", "-m", f"proposal {exp_id}: {proposal['title']}\n\n{proposal['rationale']}", cwd=wt)
        changed = [f for f in self._git("diff", "--name-only", "HEAD~1", "HEAD", cwd=wt).splitlines() if f]
        bad = [f for f in changed if self.rt.policy.mutability.level_of(f) == 0]
        if bad:
            raise EvolutionError(f"governance: patch changed Level 0 files: {bad}")
        tests = self._sandbox_run(wt, ["pytest", *(test_paths or ["tests"])], max(self.timeout, 1800))
        tests_ok = tests.exit_code == 0
        candidate = self._sandbox_bench(wt) if tests_ok else None
        comparison = self.compare(baseline, candidate) if candidate else {
            "regressions": ["regression test suite failed"], "deltas": {}, "improved_metrics": []}
        comparison["tests"] = {"ok": tests_ok, "paths": test_paths or ["tests"],
                               "output_tail": (tests.stdout + tests.stderr)[-1500:]}
        comparison["diff"] = self._git("diff", "HEAD~1", "HEAD", cwd=wt)
        comparison["security_review"] = self.security_review(comparison["diff"])
        # Code changes need not save tokens: adopt = tests pass and no benchmark regression.
        adopt = tests_ok and not comparison["regressions"]
        comparison["recommendation"] = "adopt" if adopt else "reject"
        comparison["reason"] = ("regression suite passed; no benchmark regressions"
                                + (f"; improved {', '.join(comparison['improved_metrics'])}"
                                   if comparison.get("improved_metrics") else "")) if adopt else \
            "; ".join(comparison["regressions"])
        status = "awaiting_approval" if adopt else "rejected_by_evaluation"
        if adopt:
            self.rt.approvals.request("evolution", exp_id, f"Promote code change '{proposal['title'][:80]}': "
                                                           f"{comparison['reason']}", requested_by="agent")
        self._update(exp_id, status=status, changed_files=dumps(changed), baseline=dumps(baseline),
                     candidate=dumps(candidate), comparison=dumps(comparison),
                     recommendation=comparison["recommendation"])
        self.rt.audit.record("agent", "evolution.evaluated",
                             f"Patch {exp_id}: recommend {comparison['recommendation']} ({comparison['reason'][:120]})",
                             data={"experiment_id": exp_id, "tests_ok": tests_ok})
        self._cleanup(exp_id, delete_branch=status != "awaiting_approval")
        return self.get(exp_id)

    # -------------------------------------------------------- human decisions
    def decide(self, exp_id: str, approve: bool, note: str = "") -> dict:
        exp = self.get(exp_id)
        if not exp or exp["status"] != "awaiting_approval":
            raise EvolutionError(f"experiment {exp_id} is not awaiting approval")
        appr = self.rt.approvals.for_ref(exp_id)
        if appr and appr["status"] == "pending":
            self.rt.approvals.decide(appr["id"], approve, note)
        if not approve:
            self._git("branch", "-D", exp["branch"], check=False)
            self._update(exp_id, status="rejected", decided_at=now())
            return self.get(exp_id)
        self._git("merge", "--no-ff", "-m", f"Promote {exp_id}: {exp['title']} (approved by operator)", exp["branch"])
        commit = self._git("rev-parse", "HEAD")
        self._git("branch", "-d", exp["branch"], check=False)
        self._update(exp_id, status="promoted", merge_commit=commit, decided_at=now())
        self.rt.audit.record("operator", "evolution.promoted", f"Promoted experiment {exp_id} as {commit[:10]}",
                             data={"experiment_id": exp_id, "commit": commit})
        self.rt.memory.add("system", f"Promoted: {exp['title']}", dumps({"experiment": exp_id, "commit": commit,
                                                                         "comparison": exp["comparison"]["deltas"]}),
                           source="evolution", trust="verified", validation_status="validated",
                           tags=["evolution", "promotion"])
        return self.get(exp_id)

    def rollback(self, exp_id: str) -> dict:
        exp = self.get(exp_id)
        if not exp or exp["status"] != "promoted":
            raise EvolutionError("only promoted experiments can be rolled back")
        self._git("revert", "-m", "1", "--no-edit", exp["merge_commit"])
        self._update(exp_id, status="rolled_back", decided_at=now())
        self.rt.audit.record("operator", "evolution.rolled_back", f"Rolled back experiment {exp_id}")
        return self.get(exp_id)

    # -------------------------------------------------------------- storage
    def _cleanup(self, exp_id: str, delete_branch: bool) -> None:
        d = self.rt.settings.experiments_dir / exp_id
        for wt in (d / "wt", d):  # code patches use <dir>/wt; Level 2 experiments use <dir>
            if (wt / ".git").exists():
                self._git("worktree", "remove", "--force", str(wt), check=False)
        shutil.rmtree(d, ignore_errors=True)
        self._git("worktree", "prune", check=False)
        if delete_branch:
            self._git("branch", "-D", f"experiment/{exp_id}", check=False)

    def _update(self, exp_id: str, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.rt.db.execute(f"UPDATE experiments SET {cols} WHERE id=?", [*fields.values(), exp_id])

    def get(self, exp_id: str) -> dict | None:
        row = self.rt.db.one("SELECT * FROM experiments WHERE id=?", (exp_id,))
        return _decode(row) if row else None

    def list(self) -> list[dict]:
        return [_decode(r) for r in self.rt.db.all("SELECT * FROM experiments ORDER BY created_at DESC")]


def _decode(row: dict) -> dict:
    row = dict(row)
    for k in ("opportunity", "proposal", "changed_files", "baseline", "candidate", "comparison"):
        row[k] = loads(row[k])
    return row
