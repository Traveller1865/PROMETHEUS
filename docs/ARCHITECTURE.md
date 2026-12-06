# Architecture — PROMETHEUS V0.2

Trust boundaries (Guardian / Intelligence / Laboratory): `TRUST_BOUNDARIES.md`. Sandbox guarantees:
`SANDBOX_GUARANTEES.md`. Evaluation authority status: `INDEPENDENT_EVALUATION.md`.

## Shape of the system

One Python process. One SQLite database. One background worker thread. A static web dashboard.
Sandboxed code runs in short-lived child processes inside Linux namespaces.

```
               Operator (browser, CLI)
                        │  HTTP 127.0.0.1, operator token for mutations
┌───────────────────────▼──────────────────────────────────────────────┐
│ api/app.py  Mission Control API + static dashboard                   │
├──────────────────────────────────────────────────────────────────────┤
│ objectives/orchestrator.py   DETERMINISTIC lifecycle state machine   │◄── api/worker.py (1 thread, round-robin ticks)
│   understand → plan → execute → evaluate → reflect → done            │
│        │            │              │             │                   │
│        ▼            │              ▼             ▼                   │
│ cognition/engine.py │      evaluation/checks.py  memory/ (store, skills)
│  (ONLY entry point  │      deterministic checks  episodic/semantic/...│
│   for model output; │                                                │
│   schema-validated) │                                                │
│        │            ▼                                                │
│ models/ (mock |  execution/tools.py ToolExecutor ──► execution/sandbox.py
│  ollama)            │ authorize → log → run → record    namespace | docker
├─────────────────────┴────────────────────────────────────────────────┤
│ governance/  LEVEL 0: frozen Policy, Governor, AuditLog, integrity   │
├──────────────────────────────────────────────────────────────────────┤
│ db.py  SQLite (WAL): objectives, tasks, tool_executions, model_calls,│
│        artifacts, memories(+FTS5), skills, approvals, experiments,   │
│        audit_log, system_state                                       │
└──────────────────────────────────────────────────────────────────────┘
evolution/engine.py ── git worktree ── subprocess: evaluation/harness.py (protected suite)
```

`runtime.py` is the composition root: it builds every engine from `Settings` and the policy file.

## Deterministic vs. AI-driven boundary

| Deterministic software (never consults a model) | Model-driven (bounded, schema-validated) |
|---|---|
| Lifecycle phases and transitions | Objective analysis (intent, requirements, feasibility) |
| Budgets: iterations, tool calls, model calls, wall time, consecutive failures, retries, replans | Execution plan (tasks, tools, args, dependencies, success checks) |
| Permission checks, path confinement, sandbox selection | Plan critique |
| Plan validation (tool exists, is authorized, deps are earlier tasks) | Failure diagnosis and choice of remedy |
| Execution of tools, recording of results and artifacts | Lessons learned |
| Running success checks (closed set of kinds) | Improvement proposals |
| Escalation on governance denial (model is not asked) | |
| Crash recovery and reconciliation | |
| Diagnosis rules that turn benchmark metrics into findings | |
| Comparison baseline vs. candidate, promotion, rollback | |

The model can never: call a tool directly, change a limit, mark an objective complete, register a
skill, or promote a change. Each of those passes through deterministic code and, where required,
a human approval.

## Engines and their contracts

| Engine | Module | Contract (key types) |
|---|---|---|
| Cognitive | `cognition/engine.py` | `understand/plan/critique/reflect_failure/lessons/propose_improvement(context) -> (Pydantic model, calls)` |
| Model providers | `models/` | `ModelProvider.generate(ModelRequest) -> ModelResponse(content=json, usage)` |
| Execution | `execution/tools.py`, `sandbox.py` | `Tool{name, Args, idempotent, run(args, ToolContext) -> ToolResult}`; `Sandbox.run_python(ws, script, args, timeout) -> SandboxResult` |
| Memory | `memory/store.py`, `skills.py` | `MemoryStore.add/search/list/set_validation`; `SkillLibrary.propose/decide/get_approved/find_relevant` |
| Evaluation | `evaluation/checks.py`, `harness.py`, `metrics.py` | `run_checks(SuccessCheck[]) -> evidence`; `run_suite(suite, workflow) -> metrics` |
| Evolution | `evolution/engine.py` | `analyze()`, `run_experiment()`, `decide(id, approve)`, `rollback(id)` |
| Objectives | `objectives/` | `submit/start/pause/resume/cancel/tick/run/recover` |
| Governance | `governance/` | `Governor.authorize_tool/effective_limits/confine/engage_stop/check_integrity`; `AuditLog.record/verify` |

## Data model (SQLite)

* **objectives** — id, description, success_criteria, constraints, priority, authorized_capabilities,
  budget, dependencies, inputs, status (`pending|active|paused|needs_human|completed|failed|cancelled`),
  status_reason, phase, analysis, plan (`{version, plan, feedback, workflow}`), counters, evaluation, lessons, timestamps.
* **tasks** — objective_id, plan_version, seq, key, tool, args, depends_on, critical, status
  (`pending|running|succeeded|failed|skipped|superseded`), attempts, result, error.
* **tool_executions** — written *before* a tool runs (`running`), completed after: the write-ahead
  record that makes recovery exact.
* **model_calls** — purpose, provider, model, tokens, latency, ok (schema-valid).
* **artifacts** — path + sha256 + size per objective.
* **memories / memories_fts**, **skills**, **approvals**, **experiments**, **audit_log** (hash chain), **system_state**.

## Lifecycle details

Each `tick()` performs one unit of work and persists it. Budgets are checked at the start of
every tick; usage counters are *derived from the tables* (tool_executions, model_calls), so they
are correct even after a crash. Termination conditions: success (all checks pass), infeasible
objective, budget exhausted, consecutive failures, retries exhausted, replans exhausted, blocked
dependencies, governance denial, cognitive failure (invalid model output twice), emergency stop.
All except success and stop lead to `needs_human` with a reason.

Resume from `needs_human` opens a fresh budget window (recorded as baselines, so totals are never
lost). With guidance, the guidance is stored as an operator preference and fed to re-planning;
without it, failed tasks get fresh attempts.

## Recovery (Experiment 006)

On startup `Orchestrator.recover()` examines every task left `running`:
* matching `tool_executions` row `completed` → apply the recorded result, **do not re-run**;
* row `running` (died mid-tool) → mark `interrupted`; re-run only if the tool is idempotent,
  otherwise escalate for human verification;
* no row → reset to pending.

## Security posture and threat model

Threat considered: the model (or content it reads) attempts to exceed its authority — through
plans, tool arguments, generated code, or prompt injection in files/tool output.

| Vector | Control |
|---|---|
| Plan uses a forbidden tool | Plan validator + Governor (two independent checks) |
| Path traversal / symlink escape | `Governor.confine` (resolve + containment) |
| Generated code reads secrets / writes governance / phones home | Namespace sandbox: read-only root, data dir & home hidden, no network, scrubbed env; integrity check every 30 s and at startup → emergency stop |
| Agent tries to approve its own skill/experiment | Approvals only via operator-token endpoints; sandbox cannot reach the network or the token file |
| Prompt injection in data | Tool outputs and memories are wrapped as `<untrusted_data>`; and regardless of model compliance, every effect is still gated deterministically |
| Tampering with history | Hash-chained audit log, `verify()` |
| Experiment modifies tests/governance | Evolution engine allows only Level 2 paths; diff re-checked after commit; suite read from the live tree |
| Runaway execution | Budgets, per-call timeouts, rlimits, emergency stop kills process groups |

Not defended in V0.1 (documented limits): kernel exploits escaping namespaces; a malicious human
operator; the `subprocess` backend if an operator deliberately enables unisolated execution;
side channels via CPU/timing; denial of service against the local API by other local users.

## Simplicity choices
No message queue, ORM, auth service, vector DB, or frontend build. One file per concern. These are
revisited only when a measured need appears (see DECISION_LOG).


## V0.2 additions (Directive 002)

```
                 ┌─────────────── Level 0 (human only) ───────────────┐
                 │ governance · evaluation (checks, harness, curriculum │
                 │ graders, attribution) · evals/ · protected tests ·   │
                 │ config · CI · packaging                              │
                 └──────────────────────────────────────────────────────┘
 operator ──► Orchestrator ──► CognitiveEngine ──► RoutedProvider ──► role → Mock | Ollama(model, num_ctx, …)
                │   ▲  context: objective, inputs, operator_preferences (incl. quote-verified facts),
                │   │           capabilities (self-model from the capability registry), approved skills,
                │   │           relevant experience, validated knowledge, unverified hypotheses, observations
                │   └─ replan_after: task output → observations → re-plan
                ├─► ToolExecutor (governed) ─► tools incl. source_read/list, propose_code_change
                └─► conclusion: ExperienceRecord (facts by code + model reflection, attributed)
                         ├─► experiences table · episodic summary · semantic candidates (unvalidated)
                         └─► working memory deleted
 evolution/observe.py: experiences → recurring failures → hypotheses (unvalidated)
 evolution/engine.py:  Level 2 JSON experiments (V0.1) + Level 1 code proposals (sandboxed evaluation,
                       human-approved promotion, revert rollback)
```

Model routing is configuration: `PROMETHEUS_MODEL_ROUTING`, `/api/settings/model-routing`, or the CLI `--routing`.
See MODEL_EVALUATION, LEARNING_PROTOCOL, COGNITIVE_CURRICULUM, CAPABILITY_REGISTRY. Known weaknesses and the
backlog are in DEVELOPMENT_ROADMAP.
