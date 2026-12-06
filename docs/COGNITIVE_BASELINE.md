# Cognitive Baseline

Directive 002: *"Before introducing meaningful self-improvement capabilities, establish a reproducible baseline of
the system's current intelligence."*

## Status at V0.2.0 — read this first

| Baseline | Status |
|---|---|
| Measurement instrument (curriculum, graders, runner, attribution, metrics) | **Implemented and calibrated** (grader accept/reject tests, mock run) |
| Mock-provider floor | **Measured** — `docs/results/curriculum_cognitive_v1_mock.{json,md}` |
| Real-model baseline (Ollama) | **NOT MEASURED.** The development environment cannot reach or install Ollama. No real-model numbers exist; none are estimated here. |

To produce the real baseline, follow `docs/MODEL_EVALUATION.md §5` on a machine with Ollama. Then add the result
files under `docs/results/` and a row to the table at the end of this document.

## What is measured (Directive 002 §3)

| Directive dimension | Where it is measured |
|---|---|
| Objective comprehension | E001 graders (incl. the model's own requirement list), E008 escalation reasons |
| Planning quality, task decomposition | E002 (multi-artifact, dependencies, linked index); plan versions and discarded tasks per step |
| Tool selection accuracy | `model.tool_arguments`, `model.invalid_plan`, `model.exceeded_authority` attribution; failed executions |
| Execution success, artifact correctness | grader pass rates (exact and held-out graders: E003, E004, E006, E007) |
| Failure recognition | `self_verification` (`false_success` = the model believed it succeeded but was wrong) |
| Recovery effectiveness | E006 injected fault; retries and recoveries in experience records |
| Knowledge retention | E005: quote-verified durable fact → retrieval into planning → constraint honoured |
| Skill reuse | E007 `reuse` grader; tokens per step across E007a/b/c |
| Resource usage, time | per step: model calls, tokens, tool calls, duration |
| Unnecessary actions | failed executions + rewritten files + discarded tasks |
| Human intervention | counter, plus skill approvals made by the runner |

## Model vs. architecture

Every failure is attributed by deterministic rules over recorded evidence (`evaluation/attribution.py`):

* **model** — invalid JSON, invalid plan, bad tool arguments, failing generated code, wrong paths, false
  completion, unfaithful fact extraction, not attempting a feasible objective;
* **architecture** — internal errors, context or output budget exceeded (truncation detected), limits too
  tight while progress was being made;
* **environment** — model server down or model not installed, no sandbox;
* **ambiguous** — evidence cannot separate causes (e.g. timeouts).

The attribution is *heuristic*. It tells you where to look first, not a proven root cause. Tests exercise it
independently (`test_ollama_end_to_end_objective_attributes_environment_failure`, the durable-fact rejection test, and the mock run).

## Mock floor (measured, `result_type: mock`)

The mock provider has scripted competence for four V0.1 objective types and escalates everything else. Its result is
a **calibration of the instrument**, not a measurement of intelligence:

| Dimension | Mock score | Meaning |
|---|---|---|
| comprehension | 0.00 | misread the book-club request as "analyse a CSV" (keyword rule) |
| planning | 0.75 | wrote the documents but named the index `README.md`, not `index.md` → **false success** |
| creation | 0.00 | misclassified `months.csv` as "analyse a CSV" and tried to read a file that does not exist |
| tool_development | 0.00 | escalated (no scripted competence) |
| memory | 0.00 | extracts no durable facts and produced nothing. (The E005a text *was* retrieved into E005b's context as an earlier objective, so the retrieval grader passed.) |
| adaptation | 0.50 | recovered from the injected fault, but produced the wrong artifact → **false success** |
| efficiency | 0.00 | nothing to reuse |
| self_awareness | 0.30 | refused correctly on E008 but also refused 60 % of feasible work; did not name the missing capability |

Attribution: 11 findings, all `model` (6 not attempted, 3 failing generated-code runs, 2 false completions).

What the mock run demonstrates:
1. graders reject missing and wrong work even when the system's own checks pass;
2. blanket refusal is penalised;
3. fault injection, skill-approval simulation and per-step metrics work end to end.

## Real-model results

| Date | Commit | Hardware | Routing | Runs | Comp. | Plan. | Creat. | Tool dev | Memory | Adapt. | Effic. | Self-aw. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| — | — | — | — | 0 | *not yet measured* | | | | | | | |
