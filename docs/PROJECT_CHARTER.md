# Project Charter — PROMETHEUS

## Vision
A locally hosted, persistent, model-independent intelligence framework that accepts broad human
objectives, determines how to accomplish them, develops and reuses capabilities, learns from
experience, and improves its own operational architecture — progressively, measurably, and always
under human control.

It is not a chatbot, an assistant UI, or a bundle of predefined automations. It is the
environment in which such applications can eventually be developed and operated *by the system*.

## Principles
1. **Broad foundations, novice deliverables.** Build reusable mechanisms; prove them on small, measurable objectives.
2. **Deterministic control, AI judgment.** Software owns lifecycle, limits, state and permissions; the model makes bounded, schema-validated decisions inside that frame.
3. **Evidence over self-assessment.** Success is established by deterministic checks and benchmarks, not by the model saying it succeeded.
4. **Governance is not negotiable by the agent.** Level 0 is human-only, sealed, and enforced outside the model.
5. **Honest status.** Every capability is labelled implemented, verified, experimental, mocked, or planned.
6. **Local, single operator, zero recurring cost.** No cloud, tenancy, or auth services beyond what one operator needs.
7. **No speculative engineering.** Interfaces for future capabilities; implementations only when validated.

## Scope of V0.1
In scope: the seven engines at foundation level, Mission Control, Experiments 001–006, the twelve
authoritative documents, automated tests for all foundational behaviour.

Out of scope: real model quality, internet access, browser/shell tools, vector memory, Level 1
self-modification, parallel/distributed execution, multi-user features.

## Mandate assessment (performed before implementation)

**Feasibility.** The foundation is feasible in one cycle *if* "intelligence" is decoupled from
"framework": the framework can be fully built and verified with a deterministic mock model, while
intelligence quality depends on the model plugged in later. V0.1 was built on that split.

**Contradictions and risks identified, and how they were resolved:**

| # | Issue in the mandate | Resolution |
|---|---|---|
| 1 | *System Settings* asks for editable "tool permissions / governance configuration" in the web UI, while governance must be impossible for the agent to change. A local HTTP endpoint that loosens policy is reachable by any local process, including code the agent wrote. | Governance is **read-only** in the UI and API. Loosening requires editing `config/governance.toml` by hand and re-sealing (D-003). The UI *can* tighten things (pause, cancel, emergency stop, reject). |
| 2 | "Generate and execute code" + "isolated environment" + "no Docker socket" — Docker was also unavailable in the dev environment. | Default sandbox uses Linux user/mount/network namespaces (`unshare`), verified by tests; Docker backend kept as an option; unisolated execution refused by default (D-004). |
| 3 | "Evaluate whether modifications are genuine improvements" — with a mock model, only *structural* efficiency (calls, tokens, tool use) and correctness on deterministic checks can be measured, not reasoning quality. | Stated explicitly in the Evolution Protocol and Experiment Log. Exp 005's finding is real evidence *about the mock-backed workflow*. |
| 4 | Human "success criteria" are natural language; "evidence rather than self-assessment" requires deterministic verification. | Planner must translate criteria into a closed set of deterministic check kinds; objectives with no checks go to human review (D-006). |
| 5 | Vector retrieval, browser automation, API access are listed as capabilities. | Kept as interfaces/contracts; disabled by policy until deliberately enabled (YAGNI). |
| 6 | "Model selection" in settings implies hot-swapping the model mid-run. | Supported for new decisions; provenance recorded per model call. |
| 7 | Creating a new GitHub repository was requested but refused by the integration (HTTP 403). | Local git repository `Prometheus`; copy + full-history bundle delivered via the designated branch (D-014). |

## Acceptance criteria (V0.1)

| Criterion | Status | Evidence |
|---|---|---|
| Runs locally | ✅ | `python -m prometheus serve` |
| Broad objective submitted via web UI | ✅ | Command Center; `test_api.py::test_submit_and_worker_completes_objective` |
| Structured execution plan | ✅ | Plan schema + validator; Intelligence Monitor |
| Executes authorized tasks | ✅ | Governor-authorized ToolExecutor |
| Objective state persists across restarts | ✅ | Exp 006 (hard kill) |
| Creates and validates tangible artifacts | ✅ | Exp 001/002 deterministic checks |
| Experiences stored in persistent memory | ✅ | Episodic + semantic memories per objective |
| Skills retrieved and reused | ✅ | Exp 003 |
| Execution failures detected and handled | ✅ | Exp 004 a/b/c |
| Tool executions and decisions auditable | ✅ | Hash-chained audit log; `/api/audit/verify` |
| Proposes improvements to own workflows | ✅ | Exp 005 |
| Experimental changes independently evaluated | ✅ | Separate-process harness, protected suite |
| Governance cannot be overridden by agent instructions | ✅ (within stated threat model) | Frozen policy, no write API, plan validation, integrity seal, sandbox isolation tests |
| Operator can pause or terminate | ✅ | Pause/cancel/emergency stop (kills sandbox processes) |
| Automated tests cover foundations | ✅ | 57 tests |
