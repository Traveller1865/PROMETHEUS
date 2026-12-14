# Human review and resealing procedure: `006-session-classification.patch`

This patch changes Level 0 files (`prometheus/evaluation/session.py` and a new
`tests/protected/test_session_classification.py`). Only the operator may apply it and reseal. Nothing below
runs automatically.

Patch SHA-256 when submitted: `43da598cd8790ea4546385f431e422932d3d1019ee450fa3aafc330ffbbb9c11`

## What was verified before submission (2026-12-06, operator's Mac)

Each requirement from Directive 006 has a protected test that checks it:

| Requirement | Protected test | Result |
|---|---|---|
| Historical classification does not change when current settings change | `test_changing_settings_later_does_not_relabel_history` | pass |
| Recorded conditions keep their integrity; tampering is detected (the audit log is hash-chained) | `test_altered_conditions_are_detected` | pass |
| Missing evidence is reported as `unknown (not recorded)` | `test_missing_records_are_unknown_not_reconstructed` | pass |
| Mixed-provider execution is reported as `mixed: ...`, listing every provider | `test_mixed_providers_are_reported_as_mixed` | pass |
| Procedural isolation is reported as "declared ..., not independently verified" | `test_supervised_isolation_is_declared_not_verified` | pass |
| Mock runs are labelled as framework tests | `test_mock_run_is_labelled_from_recorded_calls` | pass |
| Memories available at start come from the record | `test_memories_available_at_start_is_the_recorded_count` | pass |

With the patch applied:

- Protected suite: 35 passed, 1 failed. The failure is `test_protected_files_match_seal`, which is expected until
  you reseal.
- Full suite: 130 passed, 1 failed (the same seal test), 23 skipped.

Both runs used `TMPDIR` under the project, because Colima shares only `$HOME` with its VM.

## Procedure

Run from the project root on the PR branch, with a clean working tree.

1. Confirm the patch is the one that was reviewed:

   ```bash
   shasum -a 256 proposals/level0/006-session-classification.patch
   ```

2. Read the diff (the only files it touches are listed in it):

   ```bash
   git apply --stat proposals/level0/006-session-classification.patch
   ```

   ```bash
   less proposals/level0/006-session-classification.patch
   ```

3. Apply it, and confirm the protected suite fails only on the seal:

   ```bash
   git apply proposals/level0/006-session-classification.patch
   ```

   ```bash
   TMPDIR=$PWD/var/tmp .venv/bin/python -m pytest -p no:cacheprovider tests/protected
   ```

4. Reseal. This is the human authorization step; it records the new hashes in `config/protected_manifest.json`:

   ```bash
   .venv/bin/python -m prometheus integrity --seal
   ```

5. Verify, and run the full suite:

   ```bash
   .venv/bin/python -m prometheus integrity --verify
   ```

   ```bash
   TMPDIR=$PWD/var/tmp .venv/bin/python -m pytest -p no:cacheprovider
   ```

6. Commit the applied files and the new manifest together under your own name.

To reject the patch, do nothing: it is not applied. To back out after step 3 but before resealing:

```bash
git checkout -- prometheus/evaluation/session.py && rm tests/protected/test_session_classification.py
```

## Known limits (accepted in the design)

- Objectives that started before the orchestrator recorded `objective.conditions` classify as `unknown` for
  isolation, memories and code execution. Past results files are not rewritten.
- Declared isolation is the operator's declaration. Nothing in PROMETHEUS can verify that a responder was
  stateless.
- The hash chain detects alteration anywhere in the audit log (`AuditLog.verify` reports the first broken entry), so a classification reports integrity for the whole log, not per entry.
