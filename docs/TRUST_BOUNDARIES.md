# Trust Boundaries — Guardian, Intelligence, Laboratory

Directive 003A establishes three logical components. In V0.2 they share one Python process (the Laboratory is
already a separate sandboxed process). This document fixes the boundaries now, so they can be separated later
without redesign. It also states plainly where the separation is **not yet real**.

## The three components

| Component | Responsibility | Trust |
|---|---|---|
| **Guardian** | governance, authorization, resource enforcement, authoritative evaluation, change promotion, emergency termination | trusted; human-controlled (Level 0) |
| **Intelligence** | reasoning, planning, execution coordination, memory, learning, skill acquisition, improvement proposals | semi-trusted: its code is human-approved, but its *decisions* come from a model and are never authoritative |
| **Laboratory** | disposable isolated environment where AI-generated code, tools, workflows and candidate patches run | untrusted |

**Rule:** the Guardian must not depend on the Intelligence or the Laboratory to enforce its own authority. Data
flows from the Intelligence and Laboratory to the Guardian only as *evidence* that the Guardian validates. Control
flows only the other way.

## Module mapping (V0.2)

| Guardian | Intelligence | Laboratory |
|---|---|---|
| `config/governance.toml`, `config/protected_manifest.json` | `objectives/orchestrator.py` (lifecycle, budgets requested from the Governor) | `execution/sandbox.py` child processes (namespace / Docker) |
| `prometheus/governance/` (policy, Governor, audit chain, integrity, storage caps) | `cognition/`, `models/` | evolution worktrees `var/experiments/<id>/` |
| `prometheus/evaluation/` (graders, host-side `verify.py`) | `memory/`, `learning.py`, `capabilities.py` | generated scripts, skills under test, candidate test runs |
| `evals/`, `tests/protected/` | `execution/tools.py` (tool *coordination*; each call is authorized by the Governor) | |
| emergency stop (`POST /api/emergency-stop`, tokenless) and process-group kill | `evolution/engine.py` proposal side | |
| promotion switch `approval.code_promotion_enabled` (**off**) | `workflows/*.json` (Level 2) | |

## Boundary status — honest assessment

| Boundary | Status | Notes |
|---|---|---|
| Laboratory → Guardian (code isolation) | **enforced by the OS** on Linux (namespaces) or Docker | no network, read-only system and project, hidden home and data, resource caps; see `SANDBOX_GUARANTEES.md` |
| Laboratory → Guardian (evaluation verdicts) | **partially enforced** | benchmark verdicts are re-graded by trusted code; **test verdicts are still produced inside the candidate's process** (JUnit). Code promotion is therefore disabled. See `INDEPENDENT_EVALUATION.md` |
| Intelligence → Guardian (policy) | enforced in code, same process | policy is frozen and sealed; the model cannot call the Governor's mutators; no API changes governance. But Intelligence and Guardian code share an interpreter: a malicious *code change* to the Intelligence could subvert the Guardian. Mitigated by Level 0/1 rules: Intelligence code changes need human promotion, which is currently disabled for code |
| Intelligence → Guardian (integrity) | detect, not prevent | the manifest check runs at startup and every 30 s; tampering triggers an emergency stop. A process running as the same OS user could edit the files between checks |
| Emergency termination | same process | the stop flag is checked before every model call and tool call; sandbox jobs are killed by process group. A hung Python interpreter would need an OS-level kill (`Ctrl-C` / `kill`); the start scripts print the PID |

## Path to physical separation (not scheduled; listed so the boundaries are kept clean)

1. **Judge process** (first, required before code promotion): see `INDEPENDENT_EVALUATION.md`.
2. **Guardian service:** a small process that owns the policy, the audit chain, approvals and the kill switch. The
   Intelligence asks it for authorization over a local socket. The Guardian runs as a different OS user, so the
   Intelligence's user cannot write Guardian files.
3. **Laboratory per experiment:** already a separate process; next step is a separate OS user or a VM.

Design rule for all new code: Guardian modules must not import Intelligence modules
(`objectives`, `cognition`, `models`, `memory`, `learning`, `evolution`). `prometheus/evaluation/curriculum.py`
still imports runtime types for in-process curriculum runs. This is a known exception, removed when the judge
becomes a separate process.
