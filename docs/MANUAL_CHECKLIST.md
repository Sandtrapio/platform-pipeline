# Manual checklist (repo / org admin)

Use this after merging the Layer-2 workflows. Items are **not** automatically true just because this repository exists.

## platform-pipeline repository

- [ ] Confirm default branch is `main`
- [ ] Configure Actions access so consumer repos (e.g. infrabuilder) can call workflows in this private repo
- [ ] Protect `main` with a ruleset (PR required, no force-push, require `self-validate` checks, require branches to be up to date before merging — `self-validate.yml` only triggers on `pull_request`, so this is what keeps a merged tree validated)
- [ ] **Blocking for consumers:** create initial release tag `v1.0.0` and floating major tag `v1` (see [VERSIONING.md](VERSIONING.md)) so apps can pin `@v1` — do not ask consumers to pin `@main`
- [ ] Restrict who can push tags / create releases
- [ ] Enable secret scanning + push protection on this repo
- [ ] Confirm default `go-version` remains aligned with active Go consumers (currently `1.27.x`)

## Each application repository (e.g. infrabuilder)

- [ ] Add thin callers under `.github/workflows/` using `uses: Sandtrapio/platform-pipeline/...@v1`
- [ ] Use stable caller job ids: `ci`, `security`, `release` (and optionally `build-image`, deploy jobs)
- [ ] Add `CODEOWNERS`
- [ ] Add Dependabot or Renovate
- [ ] Create GitHub Environments (`staging`, `production`, …) with protection rules
- [ ] Configure required secrets/vars used by deploy-command (never commit secrets)
- [ ] Ruleset: require checks `ci / lint`, `ci / build`, `ci / unit-test`, `security / secrets`, plus `security / dependencies` (if opted in) and `security / iac` when applicable
- [ ] Ruleset: require PR + approvals + dismiss stale reviews
- [ ] Ruleset: block force push and branch deletion on default branch
- [ ] Verify first successful workflow run from a PR

## Organization / account (if applicable)

- [ ] Org ruleset covering all app repos (preferred over per-repo rules)
- [ ] Allowed Actions policy compatible with pinned third-party actions used here
- [ ] Org secrets/vars for shared registries or deploy credentials (least privilege)
- [ ] Repository creation policy / templates pointing at Layer-1 boilerplate + these callers
- [ ] Document who may approve production environment deployments

## Validation smoke test

- [ ] Open a PR in a consumer repo that calls `@v1`
- [ ] Confirm checks appear with expected names
- [ ] Open it as a draft, mark it ready, and confirm a new run starts and each required job runs instead of skipping
- [ ] Merge path blocked until required checks + reviews complete
- [ ] Push to `main` builds an image digest once; staging deploy uses that digest
- [ ] Tag release creates `release / artifact` (and GitHub Release if enabled)
