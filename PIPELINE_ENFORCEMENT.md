# Pipeline Enforcement Standard

Central principle: **Templates provide starting structure. Reusable workflows provide shared execution. GitHub rulesets provide enforcement.**

This repository (`Sandtrapio/platform-pipeline`) is **Layer 2 — shared execution**. Application repositories call these workflows remotely; they do not copy pipeline YAML.

## Layers

| Layer | Owner | Purpose |
|-------|--------|---------|
| 1 — Templates / boilerplate | Project templates | Starting app structure, thin workflow callers, CODEOWNERS stubs, Dependabot stubs |
| 2 — Shared execution | **This repo** | Reusable GitHub Actions workflows (`workflow_call`) for CI, security, image build, deploy, release |
| 3 — Enforcement | Org / user rulesets & settings | Required PRs, approvals, required status checks, force-push blocks, environment protections |

## Layer 2 structure (this repository)

```text
platform-pipeline/
└── .github/workflows/
    ├── ci.yml
    ├── security.yml
    ├── build-image.yml
    ├── deploy.yml
    └── release.yml
```

## Consumer pattern

Application repos keep thin callers:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
    with:
      language: go
```

Pin to a moving major tag (`@v1`) or an immutable tag/SHA for stricter control. See [docs/VERSIONING.md](docs/VERSIONING.md).

## Baseline pipeline contract

Stages every project should cover (via these workflows + rulesets):

1. Formatting / lint
2. Build
3. Unit tests
4. Dependency scan
5. Secret protection
6. SAST (not currently provided: CodeQL needs GitHub Advanced Security on private repos)
7. IaC scanning (when applicable)
8. Artifact / image build
9. SBOM
10. PR validation (enforced by rulesets + required checks)
11. Deployment (promote, do not rebuild)
12. Artifact promotion across environments

## Stable check names

Caller job IDs must stay stable so rulesets can require them:

| Required check | Caller job id | Called workflow job |
|----------------|---------------|---------------------|
| `ci / lint` | `ci` | `lint` |
| `ci / build` | `ci` | `build` |
| `ci / unit-test` | `ci` | `unit-test` |
| `security / secrets` | `security` | `secrets` |
| `security / dependencies` | `security` | `dependencies` (opt-in) |
| `security / iac` | `security` | `iac` |
| `release / artifact` | `release` | `artifact` |

With `skip-docs-only: true`, the three `ci` checks are skipped on documentation-only pull requests and report success. Default-branch pushes also need `skip-docs-only-on-push: true`. See [Documentation-only changes](docs/CONSUMER_GUIDE.md#documentation-only-changes).

With `run-only-patterns`, they are also skipped, and report success, on a pull request that changes no matching path. See [Runs only when given paths change](docs/CONSUMER_GUIDE.md#runs-only-when-given-paths-change).

## Ownership split

### This shared repo owns

- Standard CI (lint / build / unit-test)
- Scanners (dependencies, secrets, IaC)
- Artifact packaging and SBOM generation
- Common release mechanics
- Standardized deploy / promotion mechanics

### Application repos own

- Application code and project build config
- Thin workflow callers and workflow inputs
- `CODEOWNERS`, Dependabot / Renovate config
- Environment metadata and deploy-command specifics
- Intentional extensions beyond the baseline

### Org / account owns

- Rulesets (required reviews, required checks, block force push / deletion)
- Allowed Actions policies
- Org secrets / variables
- Repository creation policy and access model
- Central security features (Secret scanning, Push protection, Dependabot alerts, etc.)

## Workflow design principles

1. Thin app callers → central reusable workflows → implementation
2. Least-privilege `permissions:` at workflow and job level
3. Pin third-party Actions to commit SHAs
4. Build once; promote immutable artifacts / digests across environments
5. YAML alone is not enforcement — rulesets and environment protections are

## GitHub enforcement (not this YAML alone)

Rulesets / settings should require:

- Pull requests before merge to protected branches
- Required approvals + CODEOWNERS review
- Stale approval dismissal on new commits
- Required status checks (stable names above)
- Block force push and branch deletion
- Environment protection rules for staging / production

## Config automation preference

Prefer, in order:

1. Organization (or enterprise) rulesets
2. Terraform GitHub provider
3. `gh` / GitHub API scripts
4. Manual UI (last resort)

See [docs/GOVERNANCE.md](docs/GOVERNANCE.md) for what is documented vs what must still be configured by an admin.

## Related docs

- [README.md](README.md) — overview and quick start
- [docs/CONSUMER_GUIDE.md](docs/CONSUMER_GUIDE.md) — how apps like infrabuilder call these workflows
- [docs/VERSIONING.md](docs/VERSIONING.md) — `@v1` and pin strategy
- [docs/GOVERNANCE.md](docs/GOVERNANCE.md) — CI vs enforcement vs automation
- [examples/callers/](examples/callers/) — copy-paste thin callers
