# Learning Protocol — experience records and memory promotion

Implemented in `prometheus/learning.py` (records, memory policy), `prometheus/objectives/orchestrator.py`
(durable facts, `_learn`) and `prometheus/evaluation/attribution.py` (failure attribution).

## Principle

**Facts are recorded by code. Interpretations are produced by the model and stay unverified until a human or
an independent test validates them.** No model output becomes authoritative knowledge automatically.

## The experience record

Built at every conclusion (completed or escalated) and stored in the `experiences` table:

| Field | Source | Trust |
|---|---|---|
| objective, intent, outcome, status_reason | database | verified |
| strategy (rationale, plan versions, every task with status, reused skills) | database | verified |
| tools_used (calls / successes per tool) | `tool_executions` | verified |
| results (success-check evidence) | deterministic checks | verified |
| errors, recoveries | `tool_executions`, `decision.recovery` audit events | verified |
| inefficiencies (rewritten files, failed executions, discarded tasks, invalid model outputs) | deterministic rules | verified |
| failure_attribution (model / architecture / environment / ambiguous) | deterministic rules over evidence | verified rules, heuristic classification |
| usage (tool/model calls, tokens, retries, replans, human interventions, time) | counters | verified |
| evidence (execution ids, artifacts, audit event count) | database | verified |
| **model_reflection**: lessons, reusable knowledge, skill candidates, inefficiencies, proposed improvements | model (`lessons` role) | **generated, unvalidated** |

## What goes where

| Store | Content | Lifetime | Used for retrieval? |
|---|---|---|---|
| `experiences` | full record | persistent | no (history, analysis, hypotheses) |
| episodic memory | compact verified summary of the record | persistent | yes, as `relevant_experience` |
| semantic memory | model lessons and knowledge, trust `generated`, confidence 0.5, tag `candidate` | persistent | **only** as `unverified_hypotheses` in prompts |
| preference memory | operator statements: direct (`/api/memory/preferences`), resume guidance, or **quote-verified durable facts** | persistent | yes, as `operator_preferences` |
| procedural memory (skills) | tested code with documentation | persistent | only if **approved** by the operator |
| working memory | analysis, intermediate notes | **deleted at conclusion** | during the objective only |
| improvement proposals | inside the record | persistent | aggregated by `evolution/observe.py` into hypotheses |

Operator validation (`POST /api/memory/{id}/validation`) promotes a candidate lesson to validated knowledge. The
planner then sees it as `validated_knowledge`.

## Durable facts (memory across objectives)

During *understand*, the model may extract lasting facts ("I have a peanut allergy"). Each must include a
**verbatim quote**. The orchestrator stores the fact only if the normalised quote occurs in the operator's text. It
is then a validated preference with source `operator statement (extracted; quote verified)`. A fact whose quote
is not in the text is rejected and audited (`memory.fact_rejected`), and attribution records
`model.unfaithful_extraction`. This prevents the model from inventing operator preferences.

## Observation → hypothesis

`evolution/observe.py` aggregates attribution across experience records. Categories that recur in ≥ 2
objectives become **hypotheses** with evidence links and a pointer to where the cause probably lives (model,
Level 2 prompts, Level 1 architecture, Level 0 limits, environment). Repeated model-proposed improvements are listed
separately and labelled `model reflection (UNVERIFIED)`. Hypotheses are inputs for a human or for an evolution
experiment, never conclusions. API: `GET /api/evolution/hypotheses`.

## Verification

`tests/unit/test_cognitive_activation.py`:
* `test_experience_record_and_memory_policy`: all record fields present, working memory deleted, the episodic
  summary verified, and semantic lessons never validated.
* `test_durable_facts_require_verbatim_quote`: the true quote is stored and the fabricated quote rejected; the
  stored fact reaches the next objective's planning context.

`tests/unit/test_evolution_prep.py::test_recurring_failures_become_unvalidated_hypotheses` covers hypotheses.
