# Changelog

## [0.1.0] — 2026-12-05 — Foundation

### Added
- Governance (Level 0): frozen TOML policy, Governor (permissions, path confinement, budgets, emergency stop with
  process kill), hash-chained audit log, integrity seal of protected files (startup + 30 s runtime checks).
- Execution: governed ToolExecutor with write-ahead execution records; tools `file_read/write/list`, `calculate`,
  `python_exec`, `invoke_skill`, `propose_skill`, `memory_search`; disabled interface contracts for `shell`,
  `http_fetch`, `browser`, `database`, `external_api`.
- Sandboxes: namespace (default, verified), docker (unverified), subprocess (refused unless explicitly allowed).
- Memory: six kinds with provenance/trust/validation, FTS5 retrieval; skill library with evidence and approval.
- Models: provider abstraction, deterministic MockProvider, OllamaProvider (unverified).
- Cognition: schema-validated understand/plan/critique/reflect/lessons/propose with untrusted-data framing; plan validator.
- Objectives: persistent objectives/tasks, deterministic lifecycle, budgets, escalation, pause/resume/cancel, crash recovery.
- Evaluation: deterministic success checks, operational metrics, benchmark harness, protected core suite.
- Evolution: evidence-based findings, proposals, git-worktree experiments, independent evaluation, approval-gated
  promotion and rollback.
- Mission Control: FastAPI backend + dashboard (Command Center, Intelligence Monitor, Memory Library, Evolution
  Laboratory, System Settings); CLI.
- Tests: 57 (unit, protected, Experiments 001–006). Documentation set.
