# Delivery summary — platform-pipeline as Layer 2

## Implemented

- Reusable workflows (`workflow_call`) in `.github/workflows/`:
  - `ci.yml` — `lint`, `build`, `unit-test` (go / node / python / generic)
  - `security.yml` — `secrets` (Trivy, default on), `dependencies` (Trivy vulns, opt-in), `iac` (Checkov); no CodeQL / GHAS dependency
  - `build-image.yml` — Buildx build/push, SBOM, digest outputs
  - `deploy.yml` — environment-gated promotion via consumer `deploy-command`
  - `release.yml` — `artifact` packaging, SBOM, optional GitHub Release
  - `self-validate.yml` — contract checks for this repository
- Documentation:
  - `PIPELINE_ENFORCEMENT.md` (authoritative standard)
  - `README.md`, `docs/CONSUMER_GUIDE.md`, `docs/GOVERNANCE.md`, `docs/VERSIONING.md`, `docs/MANUAL_CHECKLIST.md`
- Example thin callers in `examples/callers/`
- Third-party Actions pinned to commit SHAs in reusable workflows
- Least-privilege default `permissions: {}` with job-scoped elevations

## GitHub configuration required

- Private-repo Actions access so consumers can `uses:` this repository
- Rulesets requiring stable check names (see enforcement doc)
- Environment protections for deploy targets
- Initial `v1.0.0` + floating `v1` tags after merge
- Org Allowed Actions / security features as applicable

**None of the above settings are asserted to already exist.**

## Automation opportunity

1. Org rulesets (best)
2. Terraform GitHub provider (`github_repository_ruleset`, environments, Actions access)
3. `gh api` scripts for inventory / drift checks
4. Manual UI (checklist)

## Manual checklist

See [MANUAL_CHECKLIST.md](MANUAL_CHECKLIST.md).

## Future boilerplate candidates

| Stays in project templates (Layer 1) | Stays here (Layer 2) | Stays in org governance (Layer 3) |
|--------------------------------------|----------------------|-----------------------------------|
| Thin workflow callers | CI / scanner implementation | Rulesets |
| CODEOWNERS, Dependabot | Action pins & job contracts | Allowed Actions |
| App Dockerfile & build config | Shared deploy/release mechanics | Org secrets / vars |
| Deploy scripts & env metadata | Pipeline standard docs | Creation policy / access model |
