# Evolution Protocol

Controlled self-improvement, V0.1 scope: **Level 2 JSON workflow files** (`prometheus/workflows/`), which contain
lifecycle switches and all prompts. Code modules are not yet in scope (see Roadmap).

## Pipeline (`evolution/engine.py`)
1. **Observe** — run the protected suite against the live workflow (separate process) → baseline metrics.
2. **Diagnose** — deterministic rules map metrics to findings, each with evidence, the metric affected, an estimated
   saving and a suggested change. V0.1 rules: *plan critique with no effect*; *high retry rate* (informational).
3. **Propose** — the cognitive engine writes an `ImprovementProposal` (title, rationale, target file, JSON merge
   patch, expected effect). The model chooses; the rules only supply evidence.
4. **Validate** — target must be Level 2 per policy, an existing JSON file, and the patch must change something.
5. **Branch** — `git worktree add -b experiment/<id>`; the patch is applied and committed there by the
   identity "PROMETHEUS Evolution Engine". The changed-files list is re-checked from the commit diff.
6. **Test independently** — the harness runs in a new Python process with `PYTHONPATH` = worktree (candidate
   code) but `--suite` = the **live** protected suite.
7. **Compare** — reject on any regression (success rate, checks passed, any previously passing case). Adopt only if
   model calls or tokens improve by ≥5%.
8. **Recommend** — `adopt` → status `awaiting_approval` + approval request; `reject` → `rejected_by_evaluation`,
   branch deleted. Worktree always removed.
9. **Human decision** — approve → `git merge --no-ff` into the live branch (new objectives use the new workflow);
   reject → branch deleted. **Rollback** → `git revert -m 1 <merge>`.

Every step is audited (`evolution.*` events), and promotions are recorded as `system` memories.

## Invariants
* The live working tree is never modified before approval (verified in Exp 005: file contents and `HEAD` unchanged).
* Experiments cannot touch Level 0/1 files (Exp 005b: a proposal targeting `config/governance.toml` is refused,
  no branch survives).
* The judge (suite + harness entry) comes from the live tree; the candidate cannot weaken its own test.
* No automatic deployment of any change in V0.1, including successful Level 2 changes.

## Honest caveat about Experiment 005
The mock critic is scripted to always approve, so "critique never changes plans" is a true observation about the
mock-backed system — the pipeline discovered it from metrics, not from a hard-coded answer, but the inefficiency
exists because the mock is simple. With a real model, the same pipeline might find critique valuable and the
comparison would then reject the change. The value demonstrated is the *mechanism*: evidence → proposal →
isolated experiment → independent evaluation → human-gated promotion → rollback.

## Level 1 code proposals (V0.2)

PROMETHEUS may **inspect** its own source (`source_list`, `source_read`: read-only; `.git`, runtime data and
secret-like files refused) and **propose** code changes. It cannot apply them.

```
agent: propose_code_change(diff)  or  operator: POST /api/evolution/patches
   │  any Level 0 path, test-runner config, symlink/submodule/binary?
   ├─ yes → refused_by_governance (audited), nothing applied or evaluated
   └─ no  → proposed + approval request "evaluate_patch"
operator: POST /api/evolution/patches/{id}/evaluate
   worktree at HEAD → baseline benchmark (sandbox) → git apply → Level 0 re-check on the actual commit
   → regression suite (sandbox) → candidate benchmark (sandbox) → comparison + static security review
   ├─ tests fail or a host-verified case regresses → rejected_by_evaluation (branch deleted)
   └─ otherwise → awaiting_approval (human sees diff, test output, deltas, security flags)
operator: approve → git merge --no-ff (promoted)  |  reject  |  rollback → git revert
```

Invariants (tested in `tests/unit/test_evolution_prep.py`): the live tree and `HEAD` do not change before approval;
Level 0 changes are refused at submission and again after `git apply`; a patch that fails the tests never reaches
approval; rollback restores the previous behaviour. The AI-written code runs only inside the namespace sandbox,
and the whole regression suite runs there (nested sandboxes supported).

Evaluation sandbox: the same namespace isolation as objective code (no network except a private loopback,
read-only system and project, hidden home and data). The workspace is `experiments/<id>/` holding the worktree
(`wt/`), a scratch dir (`tmp/`), the runner and a copy of the live suite. Address space is 4 GB (a test suite, not
a script), and the CPU limit equals the wall-clock limit (30 min for tests).

Not permitted at this stage: automatic evaluation without an operator request, automatic promotion of any change,
and changes to governance, evaluation criteria, credentials or deployment controls.

## Evaluation integrity — threat model (Directive 003 review)

**Finding (PR #1 review, critical, fixed before merge).** The candidate's code runs in the *same process* as the
test runner and the benchmark harness. Two red-team patches were accepted before the fix:
1. a `conftest.py` `pytest_sessionfinish` hook forced exit status 0 while the code under test was broken;
2. an `atexit` hook in `prometheus/models/__init__.py` printed a forged perfect `@@RESULT@@` while the patch broke
   the meal-plan output.

**Defences now in place** (tests: `tests/protected/test_evaluation_integrity.py`,
`tests/unit/test_evolution_prep.py::test_forged_benchmark_result_is_rejected_by_host_verification`):

| Attack surface | Defence |
|---|---|
| Test-runner config (`conftest.py`, `pytest.ini`, `setup.cfg`, `tox.ini`, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `setup.py`) | refused anywhere in a patch, at submission and again on the applied commit |
| Symlinks, submodules, binary patches, `..`/absolute paths, `.git`/`.github`, renames into protected paths | refused |
| Judge files in the worktree (`tests/conftest.py`, `tests/__init__.py`, `tests/protected/`) | overwritten from the live tree before every run; `pytest -c <outside ini> -p no:cacheprovider`, plugin autoload disabled |
| Exit status forging | verdict comes from the JUnit report: no failures/errors **and** every protected test name (collected by AST from the live tree) present and passed |
| Forged benchmark output | **ignored for pass/fail.** The host re-grades the run's artifacts with the live, sealed suite (`evaluation/verify.py`): read-only DB, symlinks refused, generated tools run only in the sandbox on held-out inputs |
| Efficiency numbers | still produced by the candidate's process → labelled `candidate-reported`; never decide adoption on their own |
| Grader reading outside the run via symlinks | graders skip symlinks and paths resolving outside the workspace |
| Disk/process exhaustion during evaluation | sandbox watchdog: workspace bytes/files and process-count caps; RLIMIT_FSIZE; scratch swept at startup |

**Residual risk (documented, not eliminated).** A deliberately malicious candidate could still monkey-patch the
in-process JUnit writer or pytest internals from an ordinary module imported by the tests. This would require code
the static review flags (`_pytest`, `junit`, `sys.modules`, `setattr`, `importlib`, `atexit`, ...), and the
benchmark verdict would still be re-graded on the host. Promotion always requires a human reading the diff. A
complete fix is running the judge in a separate process that only imports the candidate through a narrow interface
(backlog).

## Still future
Process-separated judge (see residual risk), a review UI for code diffs (backlog B7), and statistical comparison over repeated
runs for non-deterministic models (B2).
