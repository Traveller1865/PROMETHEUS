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

## V0.2 — Real reasoning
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
