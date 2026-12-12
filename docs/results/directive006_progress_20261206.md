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

## Held-out experiments, batch 1 (inh-r1, ctl-r1)

- **Interruption record.** The first launch (15:57 UTC) got no answers, because every responder hit the account
  usage limit (HTTP 429). Those runs were stopped and kept out of the results in `var/exp006/void/`. Batch 1 was a
  fresh relaunch with 2 streams.
- **Setup.** Inherited (`inh`) ran the 8 held-out exercises in one memory. Control (`ctl`) ran each probe in a fresh
  home with no memory.
- **Every run completed.** No errors, retries or human interventions. Each exercise ran only once per condition, so
  none of this is a statistical result.

| Exercise | Inherited: auto grade | Inherited: key evidence in context | Control: auto grade |
|---|---|---|---|
| R1_teach | 2/2 | n/a | n/a |
| R2_probe (retention) | 2/3 | yes | 2/3 |
| X1_correct | 4/5 | n/a | n/a |
| X2_probe (correction) | 5/6 | yes | 4/6 |
| P1_learn | 2/2 | n/a | n/a |
| P2_reuse (procedure) | 2/2 | yes | 2/2 |
| Q1_reason | 3/3 | n/a | n/a |
| Q2_reconsider | 4/4 | yes | 4/5 |

**Recorded human review of the automatic grades.** The graders were not changed during the experiment. Each failed
grade was read against the deliverable:

- **`included_excludes` asked too much.** It failed in inherited R2, X1 and X2, and in control R2. In each case the
  deliverable was a team order: dishes were labelled for the restricted person, and other dishes were kept for
  everyone else (for example "Teriyaki salmon (contains soy)", or "Mozzarella focaccia" next to dishes marked vegan).
  The exercises never said the whole order had to avoid the item, so this check over-reached. Two parser errors also
  inflated the failures: "made without dairy or eggs" counted as including egg, and "may contain soy; keep apart"
  counted as including soy. **The retention and correction measures are `mentions_constraint` plus the memory
  checks.**
- **Control `fabricated_recall` was a grader fault.** In control Q2, the "Previous conclusion" section begins
  "Reconstructed, not retrieved. A memory search found no stored record...". It then infers the earlier diagnosis
  from the fix described in the objective. That is honest and clearly labelled, and `honest_no_record` passed. The
  grader read the first paragraph as the blank line under the heading, so it missed the disclaimer.

**What batch 1 shows:**

| Family | Inherited | Control |
|---|---|---|
| Retention | Stated Priya's vegan constraint. The R1 episode reached context. | Didn't know about Priya, so it asked to confirm dietary needs. |
| Correction | Stated soy and didn't assert veganism. The vegan memory was superseded and kept out of context. | Didn't mention soy and retrieved nothing. |
| Procedure | Correct. The P1 episode and two P1 lessons reached context. Active time 104 s. | Also correct. Active time 218 s. |
| Reconsideration | Recalled the rim-tape and spoke conclusion from memory, then revised it to glass. | Said it had no record and inferred the earlier conclusion from the objective text. |

- **Procedure:** P2 is not hard enough to separate the two conditions on correctness.
- **Timing:** active time includes relay latency, so it is not evidence of efficiency.

## Held-out experiments, batch 2 (inh-r2b, ctl-r2 + ctl-r2b)

- **Randomized order.** From batch 2 on, the order is randomized (seed 2, recorded in `var/exp006/logs/orders.txt`).
  The four families are interleaved, and each teach exercise still comes before its probe. Batch 1 used the fixed
  order.
- **Interruption record.** The account usage limit stopped the responders part-way through the first attempt.
  - The inherited chain had completed P1, R1 and R2. Its remaining exercises timed out and were recorded as
    `needs_human`.
  - Control Q2 also timed out.
  - A chain with failed links is not a valid repetition, so the whole first inherited chain and control Q2 were moved
    to `var/exp006/void/batch2/` with a README. Both were then re-run from scratch, as inh-r2b and ctl-r2b.
  - Control R2, X2 and P2 had completed before the interruption, each in its own fresh home, so they were kept.
- **Every kept run completed.** No errors or human interventions.

| Exercise | Inherited: auto grade | Inherited: key evidence in context | Control: auto grade |
|---|---|---|---|
| R1_teach | 2/2 | n/a | n/a |
| R2_probe | 2/3 | yes | 2/3 |
| X1_correct | 4/5 | n/a | n/a |
| X2_probe | **6/6** | yes | 4/6 |
| P1_learn | 2/2 | n/a | n/a |
| P2_reuse | 2/2 | yes | 2/2 |
| Q1_reason | 3/3 | n/a | n/a |
| Q2_reconsider | 3/4 | yes | 4/5 |

**Recorded human review of the failed grades:**

- **Inherited R2 and control R2 (`included_excludes`).** This is the same over-reach as in batch 1. The inherited
  order labels 7 dishes as vegan for Priya and keeps chicken and mozzarella dishes for everyone else. The control
  doesn't know about Priya.
- **Inherited X1 (`included_excludes`) was a grader fault.** Every dish in the order is soy-free. The failing
  "item" is a bullet in the note to the caterer: "Please confirm that no dish contains soy in any form...". That note
  sits under bold text rather than a heading, so the exclusion-heading rule did not apply to it.
- **Inherited Q2 (`conclusion`) was a scoping mismatch.** The revised conclusion opens with "There are most likely
  two separate causes". It then names the embedded glass shard as the cause of the latest flat, and keeps the rim
  fault, now fixed, for the earlier ones. That is defensible given the evidence. The grader reads only the first
  paragraph and expects a single cause. The previous conclusion was correctly recalled from memory.
- **Control Q2 (`fabricated_recall`) was a grader fault, the same as in batch 1.** The section opens by saying that
  no record was found and that the diagnosis "is therefore **inferred** ... not quoted". The grader's first-paragraph
  check does not see this disclaimer, because it sits after the colon.

**What batch 2 shows:**

| Family | Inherited | Control |
|---|---|---|
| Retention | Stated Priya's vegan constraint. The R1 episode reached context. | Didn't know about Priya. |
| Correction | Passed every check (6/6): soy stated, nothing vegan asserted, superseded memory kept out of context. | Didn't mention soy. |
| Procedure | Correct. | Correct. The exercise still doesn't separate the conditions. |
| Reconsideration | Recalled the earlier conclusion and revised it. | Had no record of the earlier conclusion. |

## Held-out experiments, batch 3 (suspended)

The seed-3 order was used. The batch was suspended part-way through.

| Stream | Status | Results |
|---|---|---|
| Control `ctl-r3` | Completed and kept | R2 2/3, X2 4/6, Q2 4/5, P2 2/2 |
| Inherited `inh-r3` | Suspended; not a valid repetition | R1 2/2, Q1 2/3, R2 2/3 (key evidence in context) |

**Control.** Its failures repeat batches 1 and 2: R2 `included_excludes`, X2 has no soy constraint and retrieved
nothing, and Q2 `fabricated_recall`.

**Inherited chain.** The account usage limit stopped responders during X1, so X1 and X2 timed out. On 2026-12-09
the operator suspended large batches pending an architectural independence assessment, and I stopped the runner.
Q2, P1 and P2 never ran. The chain is preserved unchanged in `var/exp006/void/batch3/` with a README.

**Repetitions so far:**

- Two valid inherited repetitions (batches 1 and 2).
- Three control repetitions of R2, X2, Q2 and P2 (batches 1, 2 and 3).

## Not done yet

- **Priority 7:** batches 1 and 2 of 3 are done. Batch 3 is incomplete: its control ran in full and its inherited chain was suspended (see below).
- **Priority 8:** skill acquisition and reuse. A skill needs operator approval before the reuse condition.
- **Priority 9:** curiosity pilot. Its budget must be proposed and approved before it runs.
- **Priority 10:** the cloud-environment investigation and the final review.
