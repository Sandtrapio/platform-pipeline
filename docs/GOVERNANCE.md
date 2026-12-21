# Governance — CI vs enforcement vs automation

This document separates **what this repository provides** from **what must be configured in GitHub** and **what can be automated later**.

## What this repo provides (Layer 2)

| Capability | Workflow | Status |
|------------|----------|--------|
| Lint / build / unit-test | `ci.yml` | Implemented |
| Secret scan (Trivy) | `security.yml` (`secrets`) | Implemented; on by default |
| Dependency scan (Trivy) | `security.yml` (`dependencies`) | Implemented; opt-in (`enable-dependencies: true`) |
| SAST | — | **Not provided.** CodeQL needs GitHub Advanced Security on private repos; removed |
| IaC scan (Checkov) | `security.yml` (`iac`) | Implemented |
| Container build + SBOM | `build-image.yml` | Implemented |
| Artifact package + SBOM + optional GitHub Release | `release.yml` | Implemented |
| Environment deploy / promotion mechanics | `deploy.yml` | Implemented |
| Consumer docs + examples | `docs/`, `examples/` | Implemented |
| Enforcement (required checks, approvals) | — | **Not possible via this YAML alone** |

Reusable workflows create check runs when apps call them. They do **not** mark those checks as required, do **not** require reviews, and do **not** block force-pushes.

## GitHub configuration required (admin)

These settings are **not claimed to exist** until an org/repo admin configures them.

### Repository access (required for private reuse)

On `Sandtrapio/platform-pipeline` (repo admin):

1. **Settings → Actions → General → Access**
2. Choose **Accessible from repositories in the 'Sandtrapio' organization**. This covers every eligible private repository in the organization, not a chosen list. See [VERSIONING.md](VERSIONING.md#private-repository-access).

Without this, consumer `uses: Sandtrapio/platform-pipeline/...` calls fail.

### Rulesets on application repos (or org-wide)

Preferred: organization rulesets targeting all application repositories.

Minimum recommended rules for default branch (`main`):

- Require pull request before merging
- Required approvals (≥ 1; higher for production-critical repos)
- Require review from CODEOWNERS
- Dismiss stale pull request approvals when new commits are pushed
- Require status checks to pass:
  - `ci / lint`
  - `ci / build`
  - `ci / unit-test`
  - `security / secrets`
  - `security / dependencies` (if opted in)
  - `security / iac` (where applicable)
  - `release / artifact` (on release workflows / tag pipelines as applicable)
  - A skipped job satisfies a required check. See [Draft pull requests](CONSUMER_GUIDE.md#draft-pull-requests)
- Block force pushes
- Block branch deletion

### Environment protections

For each deploy environment (`staging`, `production`, …):

- Required reviewers (especially production)
- Wait timer (optional)
- Deployment branches filter (e.g. production only from tags)

### Org / account security features

Enable as licensed / available:

- Secret scanning + push protection
- Dependabot alerts / security updates
- Allowed Actions policy (prefer allow-list; SHAs already pinned in this repo)
- Default workflow permissions: read; elevate per job

## Automation opportunity

Prefer automation in this order. None of these are applied by this PR unless separately run by an admin.

### 1. Organization rulesets (best)

Configure once for all app repos. Align required checks with the stable names above.

### 2. Terraform (GitHub provider)

Candidates:

- `github_repository_ruleset` for org or repo rules
- `github_repository_environment` + protection rules
- `github_actions_repository_permissions` / org Actions permissions
- Repository collaborator / team access to `platform-pipeline`

### 3. `gh` / API scripts

Example sketches (do **not** run blindly; review targets first):

```bash
# List existing rulesets (org)
gh api orgs/<ORG>/rulesets

# Repo Actions access is UI/API specific; verify current GitHub API for
# "actions sharing" on private repos before scripting.
```

### 4. Manual UI checklist

See [MANUAL_CHECKLIST.md](MANUAL_CHECKLIST.md).

## Consumer scaffolding and future project templates

The [scaffold](CONSUMER_GUIDE.md#scaffold-an-existing-repository) installs a thin CI and security caller into an existing checkout. The application repository owns that caller and its inputs.

Project templates can supply the following files for new repositories.

- Thin `.github/workflows/*.yml` callers based on `examples/callers/`
- `CODEOWNERS`
- Dependabot / Renovate config
- App language scaffolding (`go.mod`, `package.json`, Dockerfile)
- Environment-specific deploy scripts (`scripts/deploy.sh`)
- Repo metadata (topics, labels, issue templates)

Keep in **this repo (Layer 2)**:

- Scanner and CI implementation
- Action pinning and shared job contracts
- Cross-project deploy/release mechanics
- Pipeline standard documentation

Keep in **org governance (Layer 3)**:

- Rulesets, allowed Actions, org secrets, creation policies
