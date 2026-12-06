# Developmental Observation Protocol (Directive 004)

This protocol defines what is recorded for every objective and where each item comes from. **Every field
below is already captured by V0.2.0. No new feature is needed to observe.** The source of a field determines how
much it can be trusted.

## The observation record

| Directive 004 field | Recorded in (`var/sessions/*/history.json`, or the `experiences` table) | Trust |
|---|---|---|
| Desired outcome | `objective.description`, `objective.success_criteria`, model analysis `requirements` | operator text: verified. Model's reading of it: **model output**, compared with the operator text |
| Execution strategy | `tasks` (all plan versions), `experience_record.strategy` (rationale, plan versions, discarded tasks) | verified record of what was planned. The rationale is model output |
| Independently verified results | `evaluation.grades` (session / curriculum graders, host-side) | **authoritative** |
| Agent-reported results | objective `evaluation` (the system's own success checks) | internal checks: compared with graders as `agree` / `false_success` / `false_failure` |
| Human interventions | `experience_record.usage.human_interventions`, `approvals`, audit `objective.active` events ("resumed after escalation") | verified |
| Errors and limitations | `tool_executions` (ok = 0), `experience_record.errors`, `status_reason`, `failure_attribution` | verified record. Attribution is **heuristic** |
| Relevant memory retrieval | `analysis.context_memory_ids`, plan `context_memory_ids` → `memories` | *which* memories were retrieved: verified. *Whether they were relevant or used*: judged by the evaluator (graders such as `context_retrieved`, or human review) |
| Reusable skills developed / applied | `plan.reuses_skills`, `invoke_skill` executions, `propose_skill` executions, `skills` table | verified |
| Lessons learned | `experience_record.model_reflection.lessons` | **model output, unvalidated** until the operator validates it |
| Potential architectural improvements | `failure_attribution` entries with category `architecture`, `model_reflection.proposed_improvements`, `evolution/observe.py` hypotheses | attribution: heuristic. Model proposals: **unvalidated** |

## Classifying a limitation

Each observed limitation is filed under one of the following, with the evidence that decided it:

| Class | Typical evidence | Who addresses it |
|---|---|---|
| **Model** | invalid JSON or plan, wrong tool arguments, failing generated code, false completion, unfaithful extraction, not attempting feasible work | model choice/configuration (operator), practice items, PROMETHEUS's own proposals (skills, prompts) |
| **Architecture** | internal error, context or output budget exceeded, limits too tight while progressing, missing tool for a reasonable task | first PROMETHEUS proposes (within authority); then Claude evaluates, and implements only with approval |
| **Environment** | model server down or too slow, no sandbox, hardware memory | operator (hardware, installation) |
| **Ambiguous** | timeouts, mixed evidence | more runs before concluding |

`evaluation/attribution.py` produces a first classification from deterministic rules. The evaluator (Claude) reviews
it against the raw history and records disagreements, because the rules are heuristics.

## Reporting rules

* Real-model results come only from files produced on the operator's machine. Mock runs are labelled and never
  reported as cognition.
* Report every run: failures, escalations, the false-success rate and the unnecessary-refusal rate. Do not report
  only the best run.
* Report hardware, OS, model name, digest, quantization, context size, Ollama version and measured tokens/s with
  each result. `setup` and `first-session` record these automatically.
* A finding is reported with the evidence that supports it (execution ids, grader output). Without evidence, it is
  labelled an impression.

## Baseline run sheet (operator)

1. `bash scripts/setup.sh`: approve the recommended model. Keep the report (`var/setup/`).
2. `bash scripts/start.sh`, then in a second terminal `.venv/bin/python -m prometheus first-session`.
3. `.venv/bin/python -m prometheus curriculum --out var/results/c1_run1.json`. Repeat as `run2` and `run3`.
4. Alternative configuration: write the `alternative_routing` from the setup report to `routing.json`, then run
   `curriculum --routing routing.json` three times.
5. Send back `var/setup/`, `var/sessions/`, `var/results/`. The developmental curriculum
   (`evals/developmental/PROPOSAL.md`) starts only after these are reviewed.
