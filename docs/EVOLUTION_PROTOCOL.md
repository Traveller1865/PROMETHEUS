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

## Extending to Level 1 (future)
Required before allowing code changes: candidate unit tests run in the sandbox (not the host), a per-experiment
resource budget, a static diff policy (no new imports of `subprocess/os/socket` without approval), and review UI
for code diffs. See Roadmap V0.3.
