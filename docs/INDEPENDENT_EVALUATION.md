# Independent Evaluation Authority — design (backlog, required before code promotion)

**Status: NOT IMPLEMENTED. The in-process test-reporting vulnerability is UNRESOLVED.**
Because of it, `approval.code_promotion_enabled = false` (Level 0). Code-patch evaluations still run on operator
request, but a passing result has status `evaluated_experimental`. It is evidence for a human reviewer, never
approval.

## The vulnerability

When a candidate patch is evaluated, pytest runs **inside the same Python process as the candidate's code**. Any
module the tests import can, at import time, modify pytest's internals: its result objects, the JUnit XML writer,
the exit status. The current defences raise the cost but are not a boundary:

| Current defence | Why it is not sufficient |
|---|---|
| judge files restored from the live tree; runner config refused in patches | an ordinary module can still reach `_pytest` internals once imported |
| verdict from JUnit plus every protected test name | the JUnit file is written by the candidate's process |
| static flags on suspicious code (`_pytest`, `junit`, `setattr`, ...) | keyword detection is trivially evaded (string building, `getattr`, encodings). **Not a security boundary** |
| benchmark verdict re-graded on the host from artifacts | **this one is sound**: trusted code, trusted inputs, artifacts treated as data |

## Requirements (Directive 003A §3)

1. The trusted judge never imports candidate code into its own process.
2. Candidate code executes in a separate isolated environment (the Laboratory).
3. Communication uses a narrow, validated interface.
4. Inputs, expected results and verdicts stay under trusted control.
5. Candidate-generated reports are untrusted evidence.
6. Candidate output cannot modify the evaluator, its permissions or its conclusions.
7. Resource use is measured independently where practical.

## Design

```
 GUARDIAN (trusted process, live tree, never imports candidate code)
 ┌──────────────────────────────────────────────────────────────────────┐
 │ Judge                                                                │
 │  - owns test cases as DATA: (input, expected output, comparator)     │
 │  - spawns one Laboratory job per check, with a fresh workspace       │
 │  - writes the request file; reads only the response file             │
 │  - validates the response (schema, size, types) and compares it      │
 │    with the expected values ITSELF                                   │
 │  - measures wall time, exit status, peak RSS (cgroup or wait4)       │
 │    from outside                                                      │
 └───────────────▲──────────────────────────────┬───────────────────────┘
                 │ response.json (≤ 1 MB,       │ request.json (operation +
                 │ schema-validated, untrusted) │ inputs; no expected values)
 ┌───────────────┴──────────────────────────────▼───────────────────────┐
 │ LABORATORY job (namespace / Docker): candidate worktree read-only,   │
 │ a tiny adapter that imports the candidate, performs ONE operation,   │
 │ and writes the response. No network. Killed at timeout.              │
 └──────────────────────────────────────────────────────────────────────┘
```

Key properties:
* **Expected values never enter the Laboratory.** The candidate cannot compare itself, and it cannot learn the
  answers.
* **The candidate produces outputs, not verdicts.** There is no "pass" field in the response. A forged "I passed"
  is meaningless.
* **One process per check** (or per small batch), so a candidate cannot carry state across checks to detect which
  check it is in. Inputs are randomized from seeds held by the judge where the check allows it.
* **Interface is a closed set of operations**, mirroring how the system is actually used: run an objective with
  the mock or recorded model and return the artifacts; call a tool with arguments and return its result; parse or
  validate a plan; run a skill on an input. The adapter is part of the trusted tree and is copied in fresh.
* **Behavioural tests replace pytest-in-process for the authoritative verdict.** The existing pytest suite still
  runs in the Laboratory as *advisory* evidence; developers keep using it.
* **Resource measurement from outside:** wall time and exit status from the parent; peak memory via
  `resource.getrusage(RUSAGE_CHILDREN)` / `wait4`, or via cgroup v2 `memory.peak` where available.

## Acceptance tests for the judge (must pass before `code_promotion_enabled` may be set to true)

1. Every red-team attack in `tests/protected/test_evaluation_integrity.py` and the end-to-end forged-result test.
2. **New:** a candidate that monkey-patches `_pytest` / the JUnit writer at import time, with the static flags
   evaded (obfuscated attribute access), must be rejected.
3. A candidate that writes a fake response with extra fields, oversize data, or a symlink instead of a file is
   rejected (fail closed).
4. A candidate that detects it is under evaluation (environment, paths) gains nothing: the behavioural checks
   are the real inputs.
5. Independent validation: the operator (or a reviewer other than the author) runs the red-team suite and reviews
   the judge code before flipping the switch.

## Migration plan

1. Extract the behavioural checks the protected tests already encode (benchmark cases, tool contracts, governance
   invariants) into judge-owned data files under `evals/judge/`.
2. Implement `prometheus/evaluation/judge.py` (Level 0) and `adapter.py` (Level 0, copied into each job).
3. Switch `_evaluate_patch` to the judge verdict; keep pytest results as advisory.
4. Run the acceptance tests; independent review; then a human edits `code_promotion_enabled`.
