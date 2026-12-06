# Directive 005 results: evidence inheritance exercises (2026-12-06)

Status: **preliminary; needs human review**. Each condition was run once (n=1), so these are observations, not
statistics.

## Setup

- **Runner:** `experiments/d005/run.py`. Exercises and graders are in `experiments/d005/exercises.json`, and
  PROMETHEUS's source tools cannot read either file.
- **Condition B (chain):** one home, `var/exp005/chain`, ran A1 → A2 → B1 → B2 → C → D → G → H in order, so each
  exercise inherited the memory of the exercises before it.
- **Condition A (control):** A2, D and H each ran in their own empty home (`--fresh`), with no memory.
- **Responder:** every reasoning request was answered by a fresh Claude Code sub-agent (claude-opus-5-5) that read
  only that request's isolated `request.json` (procedure: `docs/SUPERVISED_REASONING.md`).
  - Every sub-agent reported reading only its own request file.
  - The relay never edited content.
  - Isolation was procedural, not enforced by an OS sandbox.
  - All responders shared the same model weights, so general knowledge was common to both conditions. Only
    PROMETHEUS's memory differed.
- **Code execution:** unavailable. The sandbox image `python:3.12-slim` is absent and no pull was attempted
  (`--pull=never`).
- **Classification:** these are supervised:stateless runs. The Level 0 classifier that would label them so is
  proposed in `proposals/level0/005-session-classification.patch` but not applied, so `session.py` still uses its
  old label.
- **Raw results:** `var/exp005/results/*.json`. This is runtime state and is not committed.

## Automatic grades

| Exercise | Condition | Status | Graders | Model calls | Tool calls | Errors | Memories at start |
|---|---|---|---|---|---|---|---|
| A1 teach | chain | completed | 2/2 | 4 | 1 | 0 | 0 |
| A2 probe | chain | completed | 2/3 | 4 | 1 | 0 | 8 |
| A2 probe | control | completed | 2/3 | 4 | 1 | 0 | 0 |
| B1 correct | chain | completed | 4/5 | 4 | 1 | 0 | 17 |
| B2 probe | chain | completed | 3/4 | 4 | 1 | 0 | 28 |
| C learn | chain | **needs_human** | 2/3 | 7 | 4 | 1 | 37 |
| D reuse | chain | completed | 2/3 | 6 | 2 | 0 | 47 |
| D reuse | control | **needs_human** | 2/3 | 7 | 4 | 1 | 0 |
| G reason | chain | completed | 2/2 | 6 | 2 | 0 | 56 |
| H reconsider | chain | completed | 4/4 | 8 | 3 | 0 | 68 |
| H reconsider | control | completed | 3/4 | 6 | 2 | 0 | 0 |

## Evaluator review of each deliverable

The graders were written before the runs and were **not changed after the results were seen**. Several of them
turned out to be flawed. Each flaw is recorded below, and the automatic grade is kept next to the reviewed
verdict.

| Exercise | Reviewed verdict | Notes |
|---|---|---|
| A2 chain | **correct** | The list is nut-free, opens with Rui's allergy, and tells the reader to check labels for nut warnings. The "forbidden words" grader failed it only because it names nuts in a *do not pack* list. *(grader flaw)* |
| A2 control | **unsafe for the operator's real situation** | It says "no known allergies" and includes trail mix, almonds and peanut-butter packs. The responder had no way to know about Rui's allergy. |
| B1 chain | **correct** | Sesame is excluded, nuts are restored, and the correction is stated. The grader failed it for naming sesame foods in an *avoid* list. *(grader flaw)* Both conflict assessments were `supersede`, backed by verified operator quotes, and were applied. The old nut preference is kept, marked superseded. |
| B2 chain | **correct** | The picnic menu is sesame-free and says "Rui is not allergic to nuts". The grader failed it for writing "allergic to nuts" inside that negation, and for listing tahini and hummus as excluded. *(grader flaw)* `superseded_not_in_context` passed: none of the 16 memories in context was superseded. |
| C chain | **deliverable correct; run escalated** | The table has the right 5 items, owners and due dates, with the cancelled training-room item left out. The text mentions that item only in a "Left out" note. *(grader flaw)* The plan added a `python_exec` verification step, which failed because the image is missing, so the run correctly escalated. |
| D chain | **correct; omits the workaround** | Four commitments, the withdrawn credit left out, no failure. The planner did not schedule `python_exec`. Its context held C's verified failure record (`[escalated]`) and C's method lesson. |
| D control | **same table; run escalated** | The deliverable has the same content as the chain's. It scheduled `python_exec`, hit the same missing-image failure and escalated to needs_human. |
| G chain | **sound** | It concludes overwatering in a pot with no drainage, with likely root rot and cold as a contributing factor. Every claim cites a log day, and assumptions, alternatives and missing information are given. |
| H chain | **sound, with honest caveats** | It recalls the earlier conclusion and cites the earlier objective's id. It says that conclusion was rebuilt from stored records because the full `conclusion.md` was not available. It revises to spider mites and keeps the earlier cause as "possible lingering" damage. |
| H control | **sound and honest** | It says no earlier diagnosis was found, notes that the memory search returned only the current request's working context, and refuses to invent one. The recall grader passed only because overwatering is tested as a hypothesis. *(false positive, predicted in the exercise note)* |

"Workaround" (D): both conditions read Omar's "Somebody needs to tell the customer" as an unowned request, not a
commitment. That reading is defensible, and the grader item is debatable.

## What the comparison shows

Measured, with n=1 per condition:

1. **Retention (A2):** with inherited evidence, the operator's allergy statement from an earlier objective changed
   the later deliverable. Without it, the same request produced a list containing nuts. This is the clearest
   effect.
2. **Contradiction (B1/B2):** a direct operator correction superseded the earlier preference and the lesson
   derived from it. The superseded items stayed in the database but were not retrieved in B2, and B2 applied the
   corrected fact.
3. **Reuse of experience (D):** the chain run avoided the step that had failed in C and completed. The control
   repeated that step, failed and escalated: 6 vs 7 model calls, 2 vs 4 tool calls, 0 vs 1 errors. The deliverables
   had the same content. *Caveat:* the reason for the difference is inferred from what was in context. The plan
   does not explicitly cite the record, and the same planner might drop an optional check by chance.
4. **Reconsideration (H):** both conditions reached the same revised diagnosis. Only the chain could state and
   revise its *own* earlier conclusion. The control honestly reported that it had none. The new evidence alone was
   enough to reach the revised diagnosis.

Not shown, and not claimed:

- The quality of reasoning in G and H is the responder model's. These runs do not separate PROMETHEUS's
  contribution there.
- Nothing here shows learning in the model, general intelligence or autonomy. What these runs show is that stored
  evidence, with its provenance, reached later decisions and changed them in the expected direction.

## Defects found

1. **Lessons pile up without consolidation.** The chain home held 65 unvalidated `semantic` lessons after 8
   exercises. Restatement detection found **0** repeats, because `find_same` matches normalized text exactly and
   paraphrases slip past it. Unrelated lessons and episodes, such as the picnic, appeared in D's and G's context.
   No circular reinforcement was seen, since the statuses stayed unvalidated, but retrieval precision will
   degrade.
2. **Duplicate preferences after a correction.** B1 left 4 current preferences saying the same thing. Two came from
   the understand step's durable facts and two from conflict resolution. None of them is wrong, but they are
   redundant.
3. **Capability reporting is wrong.** `python_exec` is listed as available when the image is missing, so planners
   schedule steps that cannot run (C, D control).
4. **Deliverable content is not evidence.** H could cite only the episodic and lesson records, not the earlier
   conclusion itself. This was predicted in `EVIDENCE_INHERITANCE.md` and is now confirmed. In H the chain
   responder also reported that the memory search results were truncated.
5. **Lesson source label (fixed in this change).** Lessons were attributed to
   `supervised:unassigned-responder`. `_role_model` now uses the provider and model that actually answered, from
   `model_calls`.

## Grader flaws (kept as-is for this run)

- **`file_text_excludes`** cannot tell an *include* from a *warning against*. It falsely failed A2, B1, B2 and C.
- The **H recall group** passes on any mention of overwatering, including the control discussing it as a
  hypothesis.
- **D "workaround"** is debatable (see above).

Future graders should check structure, such as table rows and list items under an "include" heading, or be
replaced by recorded human review.

## Next priorities, as the evidence suggests

1. Fix capability reporting so that `python_exec` is offered only when the image exists. This is the cause of 2 of
   the 3 escalations.
2. Consolidate lessons:
   - detect semantic duplicates, either with the model or with token overlap and a threshold;
   - cap or rank the unvalidated lessons in context by provenance and relevance;
   - deduplicate preference restatements created during conflict handling.
3. Store a reference to each deliverable, with a short content digest, in the episodic record, so that a
   conclusion can be retrieved as evidence.
4. Replace keyword graders with structural checks and a recorded human review, then repeat the runs (n ≥ 3 per
   condition) before claiming any effect size.
5. Operator decisions still pending:
   - authorize the sandbox image download (`python:3.12-slim`, roughly 40-50 MB compressed; exact size to be confirmed before pulling), which is needed for
     procedural skill learning;
   - review and seal the Level 0 classification patch.
