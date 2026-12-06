# Level 0 change proposals

Files under Level 0 (governance, evaluation, protected tests, `evals/`, `config/`) change only through a human:
the operator reviews the patch, applies it, re-seals the manifest and commits. Nothing in this directory is applied
automatically.

```bash
git apply proposals/level0/<patch>
python -m pytest -p no:cacheprovider tests/protected
python -m prometheus integrity --seal      # human action: records the new hashes
```

| Patch | Directive | Status | What it changes |
|---|---|---|---|
| `006-session-classification.patch` | 006 §3 | **for review: see REVIEW-006.md** | `evaluation/session.py` gets `classify()`, which reads only recorded execution. It uses the providers and models in `model_calls`, and the `objective.conditions` audit entry that the orchestrator now writes when an objective starts: routing, declared responder isolation, the live code-execution check and memories available. It also uses tool executions and counters. It never reads the current routing or sandbox, so later setting changes cannot relabel a run. Supervised runs read "responder isolation declared X, not independently verified". Anything not recorded, including every objective that started before this change, is reported as `unknown (not recorded)`. Adds `tests/protected/test_session_classification.py` (5 tests). Past results files are not rewritten. |
| `superseded-005-session-classification.patch` | 005 §7 | superseded, do not apply | It classified from the *current* routing, so changing settings after a run would relabel it. |

Expected after applying 006: every protected test passes except `test_protected_files_match_seal`, which fails until
`integrity --seal` records the new hashes.
