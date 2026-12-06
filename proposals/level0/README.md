# Level 0 change proposals

Files under Level 0 (governance, evaluation, protected tests, `evals/`, `config/`) change only through a human:
the operator reviews the patch, applies it, re-seals the manifest and commits. Nothing in this directory is applied
automatically.

```bash
git apply proposals/level0/<patch>
python -m pytest -p no:cacheprovider tests/protected
python -m prometheus integrity --seal      # human action: records the new hashes
```

| Patch | Directive | What it changes |
|---|---|---|
| `005-session-classification.patch` | 005 §7 | `evaluation/session.py` classifies runs as deterministic mock / stateful supervised / stateless supervised / direct local / direct external (or mixed). It also records the responders that answered, human interventions, memories available at start and whether code execution was available. Adds `tests/protected/test_session_classification.py`. Past results are not relabelled. |
