# Contributing and Releasing

## Branching

* `main` is the stable, validated version. Nothing is pushed to it directly.
* All work happens on feature branches (`feature/<topic>`) and reaches `main` through a pull request.
* A pull request may be merged only when the **`regression-tests`** CI check passes
  (`.github/workflows/ci.yml`: integrity verification and the full test suite, including the protected suite).
* Changes to Level 0 files (`config/`, `prometheus/governance/`, `prometheus/evaluation/`, `tests/protected/`,
  `evals/`, `.github/`, `pyproject.toml`) need explicit human review. The PR must say so and include the re-sealed
  `config/protected_manifest.json` (`python -m prometheus integrity --seal`).

## Repository settings (manual, one-time)

The integration that created this repository was not permitted to change repository settings (HTTP 403), so the
owner must apply these once on GitHub:

1. **Branch protection for `main`** (Settings → Branches → Add rule, or a ruleset):
   * require a pull request before merging;
   * require status checks to pass: `regression-tests`;
   * require branches to be up to date before merging;
   * do not allow force pushes or deletions.
2. **Actions**: allow GitHub Actions for this repository (Settings → Actions → General).

## Versioning and releases

Semantic versioning: `MAJOR.MINOR.PATCH`. Before 1.0, a minor version marks each directive milestone.

To release:

1. Make sure `main` is green and `CHANGELOG.md` has a section for the version (move items from *Unreleased*).
2. The version in `pyproject.toml` and `prometheus/__init__.py` must match.
3. Tag and publish:
   ```bash
   git checkout main && git pull
   git tag -a v0.2.0 -m "PROMETHEUS 0.2.0 — cognitive activation"
   git push origin v0.2.0
   ```
   Then create a GitHub Release from the tag (Releases → Draft a new release). Paste the changelog section into
   the release notes.
4. Pending: `v0.1.0` should be tagged on commit `b0c4c86` ("PROMETHEUS V0.1 foundation"):
   `git tag -a v0.1.0 b0c4c86 -m "PROMETHEUS 0.1.0 — foundation" && git push origin v0.1.0`.

## Tests

```bash
pip install -e ".[dev]"
python -m prometheus integrity --verify
python -m pytest -p no:cacheprovider
```

Namespace-sandbox tests are skipped where unprivileged user namespaces are unavailable. CI enables them on
Ubuntu 24.04 (`kernel.apparmor_restrict_unprivileged_userns=0`).
