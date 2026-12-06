# Experiment Log

All V0.1 experiments are executable: `python -m pytest tests/experiments -v`.
Environment: Linux, Python 3.13, namespace sandbox, **MockProvider (deterministic, scripted competence)**.
Results below are from the run on 2026-12-05. They validate the **framework**, not model intelligence.

| # | Experiment | Result |
|---|---|---|
| 001 | Basic objective execution | ✅ PASS |
| 002 | Tool development | ✅ PASS |
| 003 | Experiential learning (reuse) | ✅ PASS |
| 004 | Failure recovery (a recover, b escalate, c bounded failing test) | ✅ PASS |
| 005 | Controlled self-improvement (+ 005b protected-file refusal) | ✅ PASS |
| 006 | Persistent autonomy (hard kill + mid-tool interruption) | ✅ PASS |

## 001 — Basic objective execution
*"Create a structured weekly meal-planning template and save it as a Markdown document."*
* Understood as `meal_plan_template` with requirements (7 days, meal slots, grocery list).
* Plan: 1 task (`file_write meal_plan_template.md`) + 3 deterministic checks.
* Verified: 3/3 checks (file exists; headings Monday…Sunday + Grocery List; Breakfast/Lunch/Dinner present).
* Recorded: episodic memory (verified) + lesson (generated, unvalidated).
* Cost: 1 tool call, 4 model calls (understand, plan, critique, lessons).

## 002 — Tool development
*"Develop a reusable tool that calculates summary statistics from a CSV file."*
* 7-task plan: write `csv_stats.py`, sample data, black-box tests; run tests in sandbox (4 tests pass, backend
  `namespace`); demo run producing `sample_summary.json`; `SKILL.md` with capabilities and limitations; `propose_skill`.
* `propose_skill` re-ran the tests in the sandbox as evidence, stored the skill as **proposed**, and opened an
  approval request. The skill was not retrievable until approved.
* Verified: 3/3 checks (tests pass on independent re-run, summary JSON, skill in library).

## 003 — Experiential learning
Second CSV objective: *"Analyze the attached sales CSV and report summary statistics."*
* Control (fresh system, no skill): wrote `analysis.py` and ran it → **2 tool calls**, code regenerated.
* Treatment (after 002 + operator approval): memory retrieval surfaced approved `csv_stats`; plan
  `reuses_skills=["csv_stats"]`, **1 tool call** (`invoke_skill`), **no `.py` file written** (verified by the
  `no_new_file_matching` check), skill usage stats incremented. Output correct (4 rows, `units.sum = 22`).

## 004 — Failure recovery
* **a. Malformed input** (row with missing field): `invoke_skill` failed (exit 3, "Malformed row at line 3").
  Diagnosis → `retry_modified` with `--skip-invalid` → success; output reports the skipped row. Lesson recorded
  ("…action 'retry_modified' with args … --skip-invalid … recovered the task").
* **b. Missing input file:** diagnosed as needing the operator → escalated to `needs_human` after one execution
  (no blind retry); episodic memory `[escalated]` recorded.
* **c. Deliberately failing test** (provider variant injects `assert 1 + 1 == 3`): test run failed, one plain
  retry, failed again → escalated. No skill was proposed or registered. Recovery actions audited: `retry`, `escalate`.

## 005 — Controlled self-improvement
Run on a disposable git copy of the repository.
* **Baseline** (protected suite, live workflow v1): 6/6 cases, 14/14 checks, 23 model calls, 15 tool calls, 23,283 tokens.
* **Opportunity identified from evidence:** "Plan-critique step never changes plans — 5 critique calls, 0 plans
  changed, 22% of model calls."
* **Proposal** (cognitive engine): `prometheus/workflows/default.json` ← `{"plan_critique": false}`.
* **Experiment:** branch `experiment/<id>` in a git worktree; candidate benchmarked in a separate process with the live suite.
* **Comparison:** success 100% → 100%, checks 14 → 14, no case regressed; model calls 23 → 18 (**−21.7%**),
  tokens 23,283 → 18,317 (**−21.3%**), tool calls unchanged. Recommendation: **adopt**.
* **Live system unchanged** (file content and git `HEAD` identical) until the human approved; approval merged the
  branch (workflow v2); rollback reverted it.
* **005b:** a provider variant proposing a change to `config/governance.toml` was refused ("Level 0"), and no branch remained.
* **Caveat:** see EVOLUTION_PROTOCOL.md — the critic is scripted to always approve; the mechanism, not the specific finding, is what generalises.

## 006 — Persistent autonomy
* Multi-document objective (4 tasks). A runner process was **hard-killed with `os._exit(137)`** right after task t2's
  tool executed but before its result was recorded on the task.
* After restart: t1 `succeeded`, t2 `running`, t3 `pending`. `recover()` reconciled t2 from its completed execution
  record **without re-running it**; the objective then completed. Exactly one execution per task (4 tasks → 4 executions).
* **006b:** simulated death *during* a tool: the execution was marked `interrupted`; the tool is idempotent, so the
  task was re-run; objective completed. (Non-idempotent tools escalate instead — by design.)


## 2026-12-05 — Cognitive curriculum v1, mock provider (calibration)
* **Setup:** `python -m prometheus curriculum --provider mock`; commit on `feature/cognitive-activation`; namespace sandbox.
* **Result type:** mock (scripted), **not** a model measurement. Files: `docs/results/curriculum_cognitive_v1_mock.{json,md}`.
* **Scores:** comprehension 0, planning 0.75, creation 0, tool development 0, memory 0, adaptation 0.5,
  efficiency 0, self-awareness 0.3 (refusal on infeasible 0.75 × attempt rate on feasible 0.4).
* **Observations:** 2 `false_success` cases (E002 index named README.md; E006 summary.json instead of total.txt):
  the model-authored checks passed while the independent graders failed, which supports backlog B3. All 11 findings were attributed to `model`.
* **Real-model runs:** none. Ollama is unavailable in the development environment (network policy). See
  MODEL_EVALUATION §5 to reproduce on local hardware.
