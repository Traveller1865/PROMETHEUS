# Decision Log

Format: decision · rationale · alternatives considered · limitations / revisit when.

### D-001 Single process, single worker thread, SQLite
* **Rationale:** one local operator; simplest thing that persists state and survives restarts. WAL mode, one serialized connection.
* **Alternatives:** Celery/Redis queue; Postgres; asyncio task graph. All add moving parts with no V0.1 benefit.
* **Limitations:** objectives advance one tick at a time (round-robin), no parallel tool execution. Revisit when throughput is measured as a bottleneck.

### D-002 Deterministic orchestrator owns control flow; the model decides inside phases
* **Rationale:** limits, termination and state must not depend on model compliance. Each tick is one persisted unit of work.
* **Alternatives:** "agent loop" where the model chooses the next action freely (ReAct-style). Harder to bound, audit and resume.
* **Limitations:** less flexible mid-plan improvisation; the model adapts via reflect/replan only. Revisit with real-model evidence.

### D-003 Governance is a sealed file, read-only from the API (challenges the mandate's editable settings)
* **Rationale:** a local HTTP endpoint that loosens permissions is reachable by any local process; making loosening a file edit + re-seal keeps "the system cannot grant itself permissions" true by construction. Tightening actions (pause, cancel, stop, reject) remain in the UI.
* **Alternatives:** editable settings in DB behind a token (token theft = privilege escalation); signed policy files (more complex, same effect for one operator).
* **Limitations:** operator must edit TOML and restart to change permissions.

### D-004 Default sandbox = Linux namespaces via `unshare`
* **Rationale:** verified locally: no network, read-only root, workspace-only writes, hidden secrets, no daemon, no Docker socket. Docker was unavailable in the dev environment.
* **Alternatives:** Docker (kept as backend, unverified), gVisor/Firecracker (heavier), bubblewrap (not installed), plain subprocess (no isolation; refused by default).
* **Limitations:** Linux only; relies on kernel namespace security; requires unprivileged user namespaces. Not a defence against kernel exploits.

### D-005 Deterministic mock model with scripted competence, clearly labelled
* **Rationale:** mandate requires tests independent of installed models; scripting the experiments exercises every framework path deterministically. Decisions read from context (e.g. reuse only if memory returned an approved skill), so retrieval is genuinely tested.
* **Alternatives:** recorded real-model responses (brittle, still not reasoning); no mock (non-reproducible tests).
* **Limitations:** demonstrates the framework, not intelligence. Out-of-script objectives escalate.

### D-006 Closed set of deterministic success-check kinds
* **Rationale:** "evidence rather than self-assessment"; a model cannot invent a check that always passes.
* **Alternatives:** LLM-as-judge (subjective, self-grading); arbitrary check scripts (agent could write trivial passing scripts — though `python_exit_zero` allows scripts, they run independently in the sandbox and the planner must still pass other checks).
* **Limitations:** natural-language criteria must be translated into checks; qualitative goals need human review.

### D-007 FTS5 keyword retrieval; vectors deferred
* **Rationale:** zero dependencies, deterministic, adequate for the small V0.1 memory.
* **Alternatives:** sqlite-vec / embeddings via Ollama.
* **Limitations:** no semantic similarity. Revisit when retrieval misses are measured.

### D-008 Evolution limited to Level 2 JSON files, via git worktree + separate-process harness
* **Rationale:** isolation (live tree untouched), traceability (commits), reversibility (revert), independent judging (suite from live tree, fresh process).
* **Alternatives:** in-process monkeypatching of configs (not isolated); copying directories (no history/rollback).
* **Limitations:** requires the project to be a git repo with a commit; merge may conflict if the operator has uncommitted edits to the same file; baseline is measured on the working tree while candidate is HEAD+patch.

### D-009 Write-ahead tool execution records + idempotency flags for recovery
* **Rationale:** exact crash recovery without re-running completed effects; verified with a real `os._exit` kill.
* **Alternatives:** checkpoint whole objective state (coarser, can duplicate work).
* **Limitations:** a non-idempotent tool interrupted mid-run escalates to the human by design.

### D-010 Operator token for mutations, localhost bind, tokenless emergency stop
* **Rationale:** minimal auth appropriate for one local user; stopping must never be blocked.
* **Alternatives:** full auth service (out of scope per mandate).
* **Limitations:** other local OS users on the same machine could issue an emergency stop (safe direction).

### D-011 Hash-chained audit log
* **Rationale:** tamper evidence for "auditable" at near-zero cost.
* **Limitations:** detects, does not prevent, rewriting by someone with DB access; no external anchoring.

### D-012 Governance denials are never sent to the model for a retry decision
* **Rationale:** permission boundaries are deterministic; asking the model invites it to argue around them.

### D-013 Skills require sandbox-validated tests and human approval; only approved skills are retrievable
* **Rationale:** procedural memory is executable — it must be evidence-backed and human-gated (mandate §4: Level 2 changes need approval in V0.1).

### D-014 Repository location
* **Rationale:** the operator asked for a new repository `Prometheus`; creating it on GitHub was refused by the integration (HTTP 403). A local git repo `Prometheus` was created; a copy and a full-history git bundle were delivered on the designated branch of the existing repository.
* **Revisit:** when the operator creates the GitHub repository, push the bundle's history to it.

### D-015 Budget windows on human resume
* **Rationale:** an escalation for budget exhaustion must be resumable without losing totals; baselines record the operator's grant explicitly (`human_interventions` counted).
