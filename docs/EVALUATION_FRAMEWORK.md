# Evaluation Framework

The system measures itself with evidence. Three layers:

## 1. Per-objective verification (`evaluation/checks.py`)
The planner proposes success checks; deterministic code executes them. Closed set of kinds:

| Kind | Evidence |
|---|---|
| `file_exists` | file present and non-empty in workspace |
| `file_contains` | all given substrings present |
| `markdown_headings` | all given headings present |
| `json_file_keys` | file parses as JSON and has the keys |
| `python_exit_zero` | script exits 0 when re-run **independently** in the sandbox |
| `skill_status` | skill library holds the named skill in an expected status |
| `no_new_file_matching` | no new files matching a glob (e.g. proves code was reused, not rewritten) |

An objective completes only if all checks pass. No checks → human review. Failing checks → re-plan with the
failures as feedback (bounded by `max_replans`) → then escalation.

## 2. Operational metrics (`evaluation/metrics.py`, `/api/metrics`)
Derived from tables, not self-report: objectives by status and completion rate; per-tool call counts,
reliability and latency; model calls/tokens/latency/invalid-output per purpose; errors, retries, replans;
human interventions (resumes after escalation); average model and tool calls per completed objective.

## 3. Benchmark suite (`evals/benchmarks/core.json`, `evaluation/harness.py`) — PROTECTED
Reproducible cases with expected terminal status, run in a throw-away home with the deterministic provider:
meal template, multi-document, CSV tool development, CSV analysis with skill, malformed-CSV recovery,
unsupported objective (must escalate, not fabricate). Metrics per case and aggregate: success rate, checks
passed, model calls (by purpose), tokens, tool calls, errors, retries, replans, critique calls/changes, duration.

**Current baseline (live workflow v1, mock provider):** 6/6 cases, 14/14 checks, 23 model calls, 15 tool calls,
~23.3k tokens (estimated), 1 error, 1 retry.

## 4. Cognitive curriculum (`evals/curriculum/`, `evaluation/curriculum.py`) — PROTECTED
Eight dimensions, independent graders with hidden ground truth, fault injection, reuse measurement. See
`docs/COGNITIVE_CURRICULUM.md` and `docs/COGNITIVE_BASELINE.md`.

## 5. Failure attribution (`evaluation/attribution.py`) — PROTECTED
Each objective's failures are classified as model / architecture / environment / ambiguous from recorded evidence,
and stored in its experience record. The curriculum adds `false_completion` and `capability_not_attempted`.

## Regression protection
* `tests/protected/` runs the suite and requires 100% expected outcomes; also checks governance invariants and
  the integrity seal. These files are Level 0 and sealed; the evolution engine always loads the suite from the
  live tree, never from its experiment worktree.
* The system may *recommend* new benchmark cases (as text in a proposal); adding them is a human action.

## Repeatability
The mock provider is deterministic, the harness uses a fresh home per run, and the sandbox has fixed
`PYTHONHASHSEED`. Duration is the only non-deterministic metric and is never used as a promotion criterion alone.

## Continuous integration
`.github/workflows/ci.yml` (job `regression-tests`) verifies the integrity seal and runs the full suite on every pull
request and every push to `main`. Merging requires this check (see CONTRIBUTING.md).

## Known limits
Token counts for the mock are estimates (chars/4). Reasoning *quality* cannot be measured with a scripted model;
when a real model is connected, the same harness measures it (`--provider ollama`), but results will vary run to run
and need multiple samples before conclusions — planned for V0.2.
