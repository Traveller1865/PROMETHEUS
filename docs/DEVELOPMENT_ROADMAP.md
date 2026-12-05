# Development Roadmap

## Implementation sequence used for V0.1 (test-driven, foundation first)
1. Data contracts (`schemas.py`) and SQLite schema (`db.py`).
2. Governance: frozen policy, audit chain, integrity seal, governor (confinement, permissions, budgets, stop).
3. Sandbox backends; isolation verified empirically before any code-execution tool existed.
4. Memory store + skill library.
5. Tools + governed executor (write-ahead execution records).
6. Model abstraction + deterministic mock; Ollama provider.
7. Cognitive engine (schema validation, untrusted-data framing) + plan validator.
8. Deterministic success checks.
9. Orchestrator lifecycle; recovery.
10. Benchmark harness + protected suite.
11. Evolution engine.
12. API, worker, dashboard, CLI.
13. Experiments 001–006 as executable tests; documentation.

## V0.2 — Cognitive activation (delivered, see CHANGELOG 0.2.0)
Delivered: the Ollama contract, per-role routing, hardware assessment, the capability registry, learning protocol,
attribution, the curriculum and governed code proposals.
**Not delivered (blocked by the environment):** real-model benchmark results.

## Architectural weaknesses found in the Directive 002 review

| # | Weakness | Effect on real models | Status |
|---|---|---|---|
| W1 | Planner saw tool names but not argument schemas | invalid tool arguments | **fixed** (self-model includes args and limitations) |
| W2 | Ollama default context window (2–4k) silently truncated prompts | incoherent plans, attributed wrongly to "the model" | **fixed** (`num_ctx` always set; truncation detected) |
| W3 | Open-loop plans: no way to look at data before deciding | blind file-dependent tasks | **mitigated** (`replan_after` + observations); no data passing between tasks yet |
| W4 | No durable facts from conversation; memory only of objectives | operator must repeat constraints | **fixed** (quote-verified facts) |
| W5 | No self-model; unavailable capabilities invisible to the model | fabrication instead of escalation | **fixed** (registry injected) |
| W6 | Success checks are authored by the same model that did the work | false completions (seen twice in the mock run) | **open**: needs independent or templated checks per intent (B3) |
| W7 | Evaluation code was not protected (Level 1) | the system could weaken its own judge through a proposal | **fixed** (Level 0) |
| W8 | Lessons were unstructured and unattributed | no learning signal | **fixed** (records + attribution) |
| W9 | Critique costs one model call per objective with no measured value | one extra model call per objective; real-model latency cost unmeasured | **open**: measure with real models (Exp 005 pipeline) |
| W10 | Level 2 evolution baseline measured on working tree vs. candidate on HEAD | unfair comparisons with uncommitted edits | **open** for Level 2; **fixed** for code patches (same-worktree baseline) |
| W11 | Single worker; one objective at a time | throughput | open (by design for V0.x) |
| W12 | Editable install could shadow worktree code in candidate evaluation | candidate measured with live code | **fixed** for patches (runner puts the worktree first on `sys.path`) |
| W13 | Tasks cannot pass outputs to later tasks except by files | more tool calls; brittle plans | open (B5) |
| W14 | Keyword (FTS5) retrieval only | misses paraphrased experience | open; measure with E005 and E007 first |
| W15 | Non-determinism: single runs per configuration | noisy conclusions | open (B2) |

## Prioritised backlog (next)

Ordered by expected effect on reliability, observability, learning and general capability:

1. **B1 — Run the real-model baseline** on the operator's machine (MODEL_EVALUATION §5) for at least two routings,
   with 3 runs each. Record the results in COGNITIVE_BASELINE and EXPERIMENT_LOG. *Blocks every model-dependent decision.*
2. **B2 — Repeated-run statistics** in the curriculum runner (`--repeat N`: mean, spread, pass@k per dimension).
3. **B3 — Independent success checks:** intent-level check templates and grader-style checks (exact values,
   held-out runs) suggested in the plan prompt. Treat `false_success` as the top-priority signal.
4. **B4 — Lesson validation loop:** a dashboard queue to validate or reject candidate lessons; confidence updated by
   reuse outcomes; stale-lesson expiry.
5. **B5 — Task output passing** (`{{t1.output}}` templating) so plans can use read results without re-planning.
6. **B6 — Curriculum v2:** more exercises per dimension (≥ 3) and harder adaptation (changed requirements
   mid-objective); add exercises when attribution reveals new failure classes.
7. **B7 — Dashboard:** capability registry, experiences, hypotheses, routing editor and code-proposal review with
   diff and security flags.
8. **B8 — Measure critique (W9)** with real models; adopt or reject `plan_critique` via the Exp 005 pipeline.
9. **B9 — `http_fetch` behind an allow-list** (V0.3), once self-awareness scores show reliable escalation.

## Recommended next milestone — V0.3 "Measured Intelligence"

Exit criteria:
* real-model baselines for ≥ 2 routings × 3 runs, published with hardware and model digests;
* `false_success` rate below 10 % of completed steps on cognitive_v1 (via B3);
* candidate lessons validated or rejected through the dashboard (B4), with retention measured on E005;
* curriculum v2 with ≥ 24 exercises;
* every decision made with an evaluation report attached.

Self-improvement remains proposal-only, with human-approved promotion. No new autonomous authority is added until
baselines show that the system recognises its own failures (`false_success` and self-awareness scores).

## Earlier plan, kept for reference: V0.2 — Real reasoning

* Validate the Ollama provider end-to-end on the core suite; record per-model results in EXPERIMENT_LOG.
* Repeated-sample benchmarking for non-deterministic models (mean, variance, pass@k).
* Plan argument templating (pass outputs between tasks) and `file_read`-driven plans.
* Lesson validation workflow (operator validates/rejects; confidence updates from reuse outcomes).
* Retrieval quality measurement; introduce embeddings only if keyword recall is shown insufficient.
* Additional evolution diagnosis rules (prompt length vs. invalid-output rate; replan frequency by intent).

## V0.3 — Wider capabilities, still governed
* Enable `http_fetch` behind an allow-list with untrusted-content labelling and per-objective network grants.
* Allow-listed `shell` commands inside the sandbox.
* Level 1 experiments for isolated modules (code diff policy, sandboxed candidate tests, diff review UI).
* Parallel objectives (worker pool) once SQLite contention is measured.

## V0.4+ — Persistent autonomy
* Scheduled/recurring objectives and objective dependency graphs in the UI.
* Browser interface (sandboxed headless browser) and approved external APIs.
* Long-horizon objectives with checkpoints and periodic human reviews.

Each step enters only with: a mandate-level justification, a DECISION_LOG entry, tests, and an
honest status label.
