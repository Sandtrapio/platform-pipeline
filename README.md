# platform-pipeline

**Layer 2 — shared execution** for the [Pipeline Enforcement Standard](PIPELINE_ENFORCEMENT.md).

This repository is the central / default remote pipeline configuration for all projects. Application repos (for example `infrabuilder`) keep thin workflow callers that remotely invoke reusable workflows here:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
    permissions:
      contents: read
    with:
      language: go
```

Templates start structure. **This repo shares execution.** GitHub rulesets enforce policy.

## Workflows

| Workflow | Purpose | Stable job names (checks) |
|----------|---------|---------------------------|
| [`ci.yml`](.github/workflows/ci.yml) | Lint, build, unit tests | `ci / lint`, `ci / build`, `ci / unit-test` |
| [`security.yml`](.github/workflows/security.yml) | Secrets, dependencies (opt-in), IaC | `security / secrets`, `security / dependencies`, `security / iac` |
| [`build-image.yml`](.github/workflows/build-image.yml) | Container build/push + SBOM | `build-image / build` (+ digest outputs) |
| [`deploy.yml`](.github/workflows/deploy.yml) | Promote artifact/digest into an environment | `deploy / deploy` |
| [`release.yml`](.github/workflows/release.yml) | Package artifact, SBOM, optional GitHub Release | `release / artifact` |

Caller job IDs must remain `ci`, `security`, and `release` for the check names above to match rulesets.

## Quick start for consumers

Run these commands from a checkout that includes the scaffold. The first previews the CI and security caller for an existing Git checkout. The second adds it to the working tree.

```bash
./scripts/scaffold /path/to/app --language go
./scripts/scaffold /path/to/app --language go --apply
```

The scaffold needs Git and Python 3.9+. It uses `@v1` by default. If the target has existing workflows, review them for overlap before adding a caller. See the [consumer guide](docs/CONSUMER_GUIDE.md#scaffold-an-existing-repository) for options and copy-paste examples.

Confirm private Actions access and verify a consumer PR run before requiring the new checks in a ruleset. Use the [admin checklist](docs/MANUAL_CHECKLIST.md) for the GitHub settings.

Full contract: [docs/CONSUMER_GUIDE.md](docs/CONSUMER_GUIDE.md).

## Local test quality check

Before committing Go or Python changes, an agent can run `scripts/quality` in the repository it is changing. For Go it lists the mutants the tests do not catch; for Python it lints the changed tests. It is advisory and no workflow runs it. See [docs/QUALITY.md](docs/QUALITY.md).

## Languages supported (initial)

- **go** (default examples)
- **node** (npm / pnpm / yarn)
- **python** (ruff + pytest)
- **generic** (pass explicit commands)

## Security posture

- Workflow default `permissions: {}`; jobs elevate least privilege only
- Third-party Actions pinned to commit SHAs in reusable workflows
- No GitHub Advanced Security dependency (no CodeQL / SARIF upload), so workflows run on private repos on any plan
- Build once, promote by digest (`build-image` → `deploy`)
- No secrets are stored in this repository

## Documentation map

| Doc | Contents |
|-----|----------|
| [PIPELINE_ENFORCEMENT.md](PIPELINE_ENFORCEMENT.md) | Authoritative standard |
| [docs/CONSUMER_GUIDE.md](docs/CONSUMER_GUIDE.md) | How apps call these workflows |
| [docs/GOVERNANCE.md](docs/GOVERNANCE.md) | CI vs enforcement vs automation |
| [docs/VERSIONING.md](docs/VERSIONING.md) | `@v1` and release tags |
| [docs/QUALITY.md](docs/QUALITY.md) | Local test quality check for agents |
| [docs/MANUAL_CHECKLIST.md](docs/MANUAL_CHECKLIST.md) | Admin checklist |
| [docs/SUMMARY.md](docs/SUMMARY.md) | Implemented / required / future split |

## Releasing this repository

After changes merge to `main`, publish `v2.x.y` and move floating `v2` as described in [docs/VERSIONING.md](docs/VERSIONING.md). Consumers should not pin `@main` for production.

## Validation in this repository

[Self-validation](.github/workflows/self-validate.yml) runs actionlint, the workflow contract checks, and the scaffold, draft gate and documentation-only detection tests. It also calls the reusable CI workflow against a [small Go module](tests/fixtures/go) and runs the reusable secret scan against the whole repository. The relative workflow references exercise the versions from the PR being checked.
