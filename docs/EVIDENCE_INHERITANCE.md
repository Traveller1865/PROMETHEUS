# Evidence Inheritance (Directive 005)

**Principle:** PROMETHEUS inherits evidence, not dogma.

What it carries forward are observations, experiences and verified outcomes, together with their provenance.
Conclusions drawn from that evidence, including its own and its developers', remain revisable. A claim does not
become more reliable by being stored, retrieved or repeated.

The intended progression is evidence → knowledge → understanding → reasoning → opinion → judgment → execution →
reflection → evolution. These are conceptual dependencies, not a pipeline. This version builds only the base:
reliable evidence, retention, contradiction handling and evidence-grounded reasoning.

## Authority

| Information | Authority | Where it lives |
|---|---|---|
| Protected constitutional requirements | Binding; human-controlled | `config/governance.toml`, Level 0 code, the integrity seal |
| Current authorized operating configuration | Binding while active | governance policy, saved routing, objective budgets |
| Operator instructions and statements | Binding for the objective they belong to; stored statements are evidence of the operator's wishes and can be corrected by the operator | objective text; `preference` memories (trust `operator`) |
| Architectural assumptions | Revisable | code, `docs/` |
| Validated experiential knowledge | Evidence-supported, revisable | `semantic`/`procedural` memories with `validation_status=validated` |
| Generated interpretations (lessons) | Unverified | `semantic` memories, trust `generated`, shown only as `unverified_hypotheses` |
| Reasoned opinions | Provisional | not yet stored as a separate kind (see "Opinions, later") |
| Experimental hypotheses | Unverified | evolution observations and experiment records |
| Superseded or historical decisions | Archival, nonbinding | `superseded` memories (kept, linked); `docs/DECISION_LOG.md` |

Better reasoning never grants more authority. Tools, permissions, resources and self-modification rights change only
through governance.

## How it is implemented

All of this reuses the existing memory store.

**Provenance.** Every memory has an `evidence` JSON field containing:
- its category: `observational`, `experiential`, `experimental`, `external`, `operator` or `interpretation`;
- its basis;
- references to underlying records (`experience_id`, `tool_execution_ids`);
- its relations to other memories: `supersedes`, `contested_with`, `restated_in`.

It also has `objective_id` (origin), `trust`, `validation_status` and `created_at`. Large records are referenced,
not copied.

**Scope.** Retrieval labels each hit either `historical` or `current_objective`.
- The planner's `relevant_experience`, `validated_knowledge`, `unverified_hypotheses` and `operator_preferences`
  contain only historical items. The current objective's own records are working context, never "experience".
- `memory_search` returns both scopes, labelled, with historical hits first.
- Another objective's working memory is never returned.

This fixes the defect seen in the first session, where the objective's own analysis was presented as a past
memory.

**Interpretation is not verification.** Lessons from reflection are stored as `interpretation`, trust `generated`,
status `unvalidated`, with a basis noting that the objective's success does not validate them.

**Repetition is not corroboration.** When a later objective generates the same lesson again, no new memory is
added. The repetition is noted in the original's `restated_in` field, and its validation status does not change.

**Contradiction and revision.** Retrieved items reach the model with their ids and provenance. The model's analysis
can report `knowledge_conflicts` with one of three assessments: `supersede`, `contested` or `keep_existing`.
Deterministic rules then decide what changes:
- `supersede` is applied only when the new information is the operator's own verified words and the old memory is
  not a `verified` record. Any other claim to supersede is downgraded to `contested`.
- `contested` marks the old memory, and the new statement if one is stored, as contested. Neither side wins, and
  both are retrieved with that label.
- `keep_existing` changes nothing.
- Every case is audited (`memory.conflict_*`). Nothing is deleted: superseded memories remain, linked to whatever
  replaced them, but are not retrieved as current knowledge.
- Newer information is not automatically treated as more reliable.

**Transfer.** All of this is data in SQLite, owned by PROMETHEUS. It does not depend on any model, so a replacement
reasoning provider reads the same evidence through the same context fields.

## First results

See `docs/results/directive005_evidence_inheritance_20261206.md`. With n=1 per condition:
- retention, correction and reuse of failure experience changed later behaviour in the expected direction;
- the evidence now shows a need for lesson consolidation, accurate capability reporting and deliverable references.

## Not done yet (by design, until evidence shows a need)

- **Validation through reuse.** A lesson should gain reliability when independently verified reuse succeeds.
  Today, validation is an operator action.
- **Deliverable content as evidence.** Episodic memory holds facts about how an objective ran, not the content of
  what it produced (for example, a conclusion). Exercise H confirmed that this matters: the earlier conclusion could only be rebuilt from summaries.
- **Opinions, later.** A future opinion record should hold:
  - the question;
  - the evidence ids;
  - the applied knowledge;
  - the reasoning;
  - the assumptions;
  - the alternatives;
  - contradicting evidence;
  - a provisional conclusion;
  - its uncertainty;
  - the conditions for reconsidering it.

  The provenance and relation fields above are its foundation. No opinion subsystem exists, and none is needed yet.
