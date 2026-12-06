# Directive 006: progress so far (2026-12-06, interrupted)

Status: **in progress**. The work stopped at priority 7 (repeated experiments), because the account's usage limit
stopped the stateless responders.

## Done

1. **Sandbox dependency.**
   - `python:3.12-slim` (linux/amd64) was 43.3 MB compressed according to the registry, matching the estimate.
   - The Colima VM cannot resolve DNS, so `docker pull` failed. I didn't change any VM settings. Instead, the image
     came from Docker Hub's registry API on the host: 4 layers, every SHA-256 digest verified. It was then loaded
     with `docker load`.
   - `scripts/verify_sandbox.py` passed 10 of 10 probes:
     - code executes;
     - network and DNS are blocked;
     - the root filesystem is read-only;
     - the workspace is writable;
     - host paths are hidden;
     - jobs run as uid 65534;
     - a 2 GB allocation fails;
     - forking is capped at 31 processes;
     - the timeout kills the job;
     - an external kill cancels it, with no containers left over.
   - **Limitation:** Docker jobs get 15 s of start-up slack, so an 8 s timeout ended after 23 s.
   - **Finding:** Colima shares only `$HOME` with the VM. A workspace anywhere else is mounted empty. That was the
     real cause of the 2 "pre-existing" failures, because the benchmark harness (Level 0) uses the system temp
     directory. The sandbox now fails with a clear message in that case.
   - **Tests:** 123 passed, 0 failed, 23 skipped with `TMPDIR` under the home directory. With the default macOS
     `TMPDIR`, the 2 benchmark tests fail, correctly: the sandbox there is not operational.
2. **Capability awareness.**
   - Each tool reports a readiness ladder: defined, permitted, dependencies present, operational, demonstrated.
   - Sandbox tools are offered to the planner only after a bounded live check passes.
3. **Classification.**
   - When an objective starts, the orchestrator records the routing, the declared responder isolation and how it
     is verified (procedural only), the live code-execution check and the memories available.
   - `proposals/level0/006-session-classification.patch` classifies runs from recorded execution only and reports
     anything unrecorded as unknown. It replaces the 005 patch, which read the current routing.
   - **The patch is not applied** and awaits human review and resealing.
4. **Consolidation** (`prometheus/memory/consolidate.py`, explainable word overlap):
   - paraphrase clusters, which only link records;
   - possible-conflict detection that is aware of negation;
   - task-specific vs general scope hints;
   - correction propagation: interpretations that rested on a superseded record become *contested*;
   - relevance-ranked context with one record per cluster.
   - Nothing is deleted or upgraded.
5. **Original evidence.**
   - Episodic records reference their artifacts and inputs, with SHA-256 hashes and short excerpts.
   - `memory_search(open_evidence=true)` returns the originals with an integrity check, restricted to earlier
     objectives' workspaces.
6. **Graders.**
   - `experiments/d006/graders.py` is structure- and negation-aware.
   - Calibration reached **19/19** agreement on labelled practice examples, after 2 fixes found in calibration
     (17/19 on the first pass).
   - The Directive 005 graders and results are unchanged.

## Retrieval quality before and after

Source: a copy of the Directive 005 chain memory, cut back to what existed at each probe
(`experiments/d006/retrieval_eval.py`). Each cell gives baseline / revised.

| Probe | Items | Off-topic | Stale shown as current | Key episode reached |
|---|---|---|---|---|
| A2 | 4 / 3 | 0 / 0 | 0 / 0 | yes / yes |
| B2 | 6 / 6 | 0 / 0 | 0 / 0 | yes / yes |
| C | 7 / 3 | 7 / 3 | 1 / 0 | n/a |
| D | 8 / 4 | 4 / 1 | 0 / 0 | yes / yes |
| G | 9 / 5 | 9 / 5 | 0 / 0 | n/a |
| H | 8 / 5 | 4 / 1 | 0 / 0 | yes / yes |

Caveats:

- **The numbers are optimistic.** The relevance rules were tuned on these same 6 probes, so the held-out
  exercises are the real test.
- **The stale metric was revised after the first run.** The first version counted the correction itself as
  stale.
- **Duplication was not the cause.** The lessons were not paraphrases (0 clusters at a 0.6 overlap), so the
  accumulation came from many narrow lessons.
- **Correction propagation over-flags.** For example, "snack quantities sized for two" was marked contested.

## Not done yet

- **Priority 7:** repeated experiments on held-out exercises (`experiments/d006/exercises.json`), 3 repetitions per
  condition in random order. The streams were launched once, but no request was answered before the usage limit,
  so those runs were stopped and voided (`var/exp006/void/`) and must be restarted.
- **Priority 8:** skill acquisition and reuse. A skill needs operator approval before the reuse condition.
- **Priority 9:** curiosity pilot. Its budget must be proposed and approved before it runs.
- **Priority 10:** the cloud-environment investigation and the final review.
