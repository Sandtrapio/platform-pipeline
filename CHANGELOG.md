# Changelog

## Unreleased

### Fixed

- `ci.yml`: `ci / changes` uses the caller's `runner` label, so documentation-only detection can run on the same self-hosted runner as the other CI jobs. The default remains `ubuntu-latest`.

### Added

- `scripts/quality`: an advisory local check for Go test quality (Gremlins mutation testing and the `usetesting` lint rule), run by hand or by an agent. No workflow, check name or caller changes. See [docs/QUALITY.md](docs/QUALITY.md).
- `scripts/quality`: Python test lint (Ruff's `PT` rules without `PT018`) on every test file, reporting every finding, when a `.py` file changed or with `--full`. No Python mutation testing: the output says `not run`. A repository with Python tests now needs Ruff 0.17.8 on `PATH`, and "no Go files changed" now reads "no Go or Python files changed".
- `ci.yml`: new `skip-docs-only` input (default `false`) skips `lint`, `build` and `unit-test` when every changed file is documentation, and `docs-patterns` (default `**/*.md`) says what documentation is. Paths under `.github/` never count. It covers pull requests; `skip-docs-only-on-push` (default `false`) adds default-branch pushes, which can hide an earlier failed push. A new `ci / changes` job does the detection; it shows as skipped for callers that do not opt in. See [Documentation-only changes](docs/CONSUMER_GUIDE.md#documentation-only-changes).
  - Existing callers need no change. Opt in only after your pin declares the input.
  - Like the draft skip below, it is in `v2` and not in `v1`.
- `ci.yml`: new `single-job` input (default `false`) runs the documentation-only check, lint, build and unit tests as steps of one job named `check`, so a call bills one job instead of up to four. Existing callers need no change; the default keeps today's jobs and check names. Not in `v1`. `self-validate.yml` uses it for both its `ci.yml` calls, which cuts a pull request run from nine billed minutes to four in the measured run. A new push to a pull request also cancels the superseded `self-validate` run. See [One job per call](docs/CONSUMER_GUIDE.md#one-job-per-call-fewer-billed-minutes).

### Changed (defaults)

- **Needs a caller change:** `ci.yml`, `security.yml` and `build-image.yml` skip their jobs on draft pull requests. The new `run-on-draft` input (default `false`) restores the old behaviour. Callers must add `types: [opened, synchronize, reopened, ready_for_review]` to their `pull_request` trigger before taking this change; without it, marking a pull request ready starts no run. The scaffold and the example callers now include it.
  - A skipped job satisfies a required status check, so confirm that the jobs ran before merging. See [Draft pull requests](docs/CONSUMER_GUIDE.md#draft-pull-requests).
  - **Released as `v2`; `v1` stays at `bfa08a4`.** Before a pull request caller moves to `@v2`, it must list `ready_for_review` in its `pull_request` trigger, keeping its existing filters and types. Check open draft pull requests too, and update any branch that still carries the old caller. See [VERSIONING.md](docs/VERSIONING.md).
  - Callers to check: `sbade`, `paper-trail`, `sandtrap`, `infrabuilder`, `mockl-infra`, `hydro-image-analyzer` and `agent-framework`. Search again before releasing in case there are others.

### Removed

- `security.yml`: CodeQL `sast` job and both `github/codeql-action/upload-sarif` steps. All of them need GitHub Advanced Security on private repos, so they failed for private consumers. Trivy and Checkov now print findings to the job log, and the jobs drop `security-events: write`. The `security / sast` check no longer exists; remove it from any ruleset that requires it.

### Changed (defaults)

- `security.yml`: `enable-dependencies` now defaults to `false`, so the Trivy dependency / vulnerability scan is opt-in. Callers that omit the input no longer get a `security / dependencies` check.

### Fixed (docs / examples)

- The `ci` and `security` example callers now grant `permissions: contents: read` on the caller job. With top-level `permissions: {}` and no job-level grant, GitHub rejected these workflows at startup. Consumers that copied the old examples need the same change.

### Added

- `scripts/scaffold`: preview and install a thin CI and security caller in an existing Git checkout.
- `security.yml`: new `secrets` job (`security / secrets`) that runs the Trivy secret scan on its own, controlled by the new `enable-secrets` input (default `true`). The secret scan used to live inside `dependencies`.

### Deprecated

- `security.yml` inputs `language` and `enable-sast` are ignored. They are still accepted so existing `@v1` callers don't fail input validation.

### Fixed

- `security.yml`: bump `aquasecurity/trivy-action` v0.30.0 → v0.36.0. v0.30.0 references `aquasecurity/setup-trivy@v0.2.2`, a tag that no longer exists; v0.36.0 pins setup-trivy v0.2.6 by SHA.

### Changed

- **Breaking for Go consumers:** the default Go toolchain for `ci.yml` / `release.yml` (and the Go examples) is now **`1.27.x`** (was `1.24.x`), and the default `golangci-lint-version` is **`v2.15.0`** (was `v1.64.5`). `golangci/golangci-lint-action` is bumped v6.5.2 → v9.3.0, because v6 cannot run golangci-lint v2.
  - golangci-lint v2 reads a different config format. Consumers with a `.golangci.yml` must migrate it (`golangci-lint migrate`) before taking this change, or pin `golangci-lint-version: v1.64.5` (v1 cannot lint a Go 1.27 module, so also keep `go-version: "1.24.x"`).
  - Consumers should pass `go-version` explicitly so a later default change does not move them.

### Added

- Initial Layer-2 reusable workflows: `ci`, `security`, `build-image`, `deploy`, `release`
- Self-validation workflow for contract and documentation checks
- Pipeline Enforcement Standard document and consumer / governance docs
- Example thin callers, including an infrabuilder-oriented pipeline reference
