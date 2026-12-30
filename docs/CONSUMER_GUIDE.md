# Consumer guide — calling `Sandtrapio/platform-pipeline`

Application repositories (for example `infrabuilder`) should keep **thin workflow callers** that remotely invoke the reusable workflows in this repository.

## Prerequisites

1. Read access from the consumer repo to `Sandtrapio/platform-pipeline` (private Actions access).
2. GitHub Actions enabled on the consumer repo.
3. No GitHub Advanced Security is required. Scanner findings appear in the job log; nothing is uploaded to code scanning.
4. Pin a version (`@v1` recommended to start). See [VERSIONING.md](VERSIONING.md).

## Scaffold an existing repository

The scaffold runs from a `platform-pipeline` checkout with Git and Python 3.9 or later. Preview the caller before applying it.

```bash
./scripts/scaffold /path/to/app --language go
./scripts/scaffold /path/to/app --language go --apply
```

The command previews `.github/workflows/pipeline.yml` by default. It uses the consumer's local `origin/HEAD` to select the default branch and pins the reusable workflows to `@v1`. Pass `--branch` if `origin/HEAD` is missing or stale, and `--ref` to select a version tag or full commit SHA.

| Option | When to use it |
|--------|----------------|
| `--language go\|node\|python\|generic` | Choose the CI toolchain. For `generic`, supply a command for each enabled CI job. |
| `--language-version`, `--package-manager` | Override the shared toolchain version or select `npm`, `pnpm`, or `yarn` for Node. |
| `--working-directory` | Set the repo-relative project directory for CI and Trivy scans. |
| `--lint-command`, `--build-command`, `--test-command` | Use project-specific commands in place of the defaults below. |
| `--skip lint\|build\|unit-test` | Disable an inapplicable CI job. Repeat for each job to skip. |
| `--dependencies`, `--iac-directory` | Opt in to dependency scanning or turn on Checkov for a repo-relative directory such as `.`. Secret scanning is enabled by default. |

If the proposed file is already installed, the command reports success without rewriting it. If `pipeline.yml` differs, use the preview to edit that file. If the command lists other workflows, review their triggers, jobs, and required checks. Adapt an existing workflow if its jobs overlap. If a separate caller is appropriate, use `--apply --allow-existing-workflows` after review.

Review the working tree and verify the enabled checks on a PR before adding them to a ruleset. Disabled jobs can still appear as skipped. Follow the [admin checklist](MANUAL_CHECKLIST.md) for private Actions access and repository settings. The application repository owns CODEOWNERS and dependency update configuration. Use the full example below when the project needs image build, release, or deploy.

## Minimal Go consumer (PR validation)

Create `.github/workflows/pipeline.yml` in the app repo:

```yaml
name: pipeline

on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  push:
    branches: [main]

permissions: {}

jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
    permissions:
      contents: read
    with:
      language: go
      go-version: "1.27.x"

  security:
    uses: Sandtrapio/platform-pipeline/.github/workflows/security.yml@v1
    permissions:
      contents: read
    with:
      # Set enable-iac: false if the repo has no Terraform/K8s/CloudFormation
      enable-iac: true
      iac-directory: "."
```

Resulting checks suitable for rulesets:

- `ci / lint`
- `ci / build`
- `ci / unit-test`
- `security / secrets`
- `security / dependencies` (only when `enable-dependencies: true`)
- `security / iac`

## Draft pull requests

The `ci`, `security` and `build-image` jobs skip while a pull request is a draft, at any revision that declares the `run-on-draft` input. See [CHANGELOG.md](../CHANGELOG.md) for whether your pin includes it.

The caller's `pull_request` trigger must list `ready_for_review`, as in the examples here. It is not one of GitHub's default activity types. Without it, marking a pull request ready starts nothing and the checks stay skipped until the next push. Keep the filters and other types your trigger already has.

### Check that the jobs ran

A skipped job [reports success](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions), including as a required status check. Green checks do not show that anything ran. GitHub does not merge a draft, but the draft run's skipped checks are still on the head commit when you mark it ready. Before merging, confirm that a new run started for that commit and that each job you rely on ran.

- A workflow that marks a pull request ready with its own `GITHUB_TOKEN` [starts no run](https://docs.github.com/en/actions/concepts/security/github_token) for that event. Mark it ready as a user, or with a GitHub App or personal access token.
- A caller decides which events reach a job. The full example below runs `build-image` only on pushes, so it builds no image for any pull request.

### Run on drafts

Pass `run-on-draft: true` to each shared workflow that should run on drafts. It takes effect only when both are true:

- The pinned revision declares the input. An older revision, including `v1`, rejects the workflow because the input is unknown. Add the event types first, and pass the input once your pin supports it.
- The caller invokes the job on drafts. A condition such as `if: github.event.pull_request.draft != true` on the calling job skips it whatever `run-on-draft` says.

## Documentation-only changes

`ci.yml` can skip `lint`, `build` and `unit-test` when every changed file is documentation. It is off by default, and is a `v2` input: `v1` rejects it, as it does `run-on-draft`. Turn it on in the caller:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v2
    permissions:
      contents: read
    with:
      language: go
      skip-docs-only: true           # pull requests
      # skip-docs-only-on-push: true # default-branch pushes too; see below
      # docs-patterns: |
      #   *.md
      #   docs/**/*.md
```

The pinned revision must declare the input. An older one rejects the workflow because the input is unknown. See [CHANGELOG.md](../CHANGELOG.md) for whether your pin includes it. No new permission is needed. Do not add `paths-ignore` to the caller: a workflow that does not start leaves required checks pending.

With the input on, a `ci / changes` job reads the change and the three jobs keep their names. A skipped job [reports success](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions), including as a required status check.

### What counts as documentation

`docs-patterns` holds one glob per line, matched against the whole path from the repository root, whatever `working-directory` says. The default is `**/*.md`: every Markdown file, root files included. Files under `docs/` are not documentation just for being there.

| Syntax | Matches |
|--------|---------|
| `*` | any characters within one path segment |
| `?` | one character within a segment |
| `**/` | zero or more directories |
| `**` | anything, `/` included |

Everything else is literal and case-sensitive. Negation (`!`) is not supported: it fails the `changes` job, and CI runs. Setting `docs-patterns` replaces the default.

A path with a `.github` directory in it is never documentation, `.github/*.md` included.

If the build or tests read Markdown (a static site, embedded help, documentation tests), either list only the patterns that the application does not read, or leave `skip-docs-only` off.

### What is compared

| Event | Compared |
|-------|----------|
| `pull_request` | GitHub's merge commit against the current base, so every commit of the pull request counts |
| `push` to the default branch, with `skip-docs-only-on-push` | the previous tip against the pushed tip |
| anything else, including tags, other branches and other pushes | nothing: CI runs |

Additions, deletions and both paths of a rename count. CI also runs when the change is empty, on a new, deleted or force-pushed ref, when the previous tip cannot be read, and when the `changes` job fails for any reason.

### Documentation-only pushes

`skip-docs-only-on-push` is separate and off by default, because a push is compared only with the previous tip, not with the last tip that passed. If the CI of a code push failed or was cancelled (for example by `concurrency` with `cancel-in-progress`), a later documentation push skips CI and reports success. A caller job with `needs: ci` then builds or deploys code that never passed. Turn it on only if nothing is built or deployed on the strength of that run, or if something else stops an untested tip.

### What still runs

`security.yml` is unaffected, so the secret scan runs on documentation changes. `build-image.yml`, `release.yml`, `deploy.yml` and the conditions of your caller jobs are unchanged: a documentation push that builds or deploys today still does, and by default it runs CI first. The `changes` job uses the caller's `runner` input, which accepts one hosted or self-hosted runner label and defaults to `ubuntu-latest`. On a draft it skips like the other jobs.

For documentation-only detection, put `python3` and Git 2.18 or later on the self-hosted runner's `PATH`. Detection in either `changes` or `check` uses a partial clone, so a reused workspace can still lack historical file contents after a full-history fetch. Use a fresh, unfiltered full-history checkout for jobs that need those contents offline.

## One job per call (fewer billed minutes)

GitHub bills every job separately and rounds each up to a whole minute. `ci.yml` normally runs `changes` (only with `skip-docs-only`), `lint`, `build` and `unit-test` as separate jobs, so a call of about 75 seconds of work bills four to six minutes. Set `single-job: true` to run the same detection, lint, build and test commands as steps of one job named `check`:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v2
    permissions:
      contents: read
    with:
      language: go
      single-job: true
      skip-docs-only: true   # optional; detection is the first step, not a billed job
```

- Check that your pinned release declares `single-job` before you pass it: an older revision, including `v1`, rejects the workflow because the input is unknown.
- The check is named after your caller job: with a caller job `ci` it is `ci / check`, with a caller job `web` it is `web / check`. `ci / lint`, `ci / build`, `ci / unit-test` and `ci / changes` then show as skipped, which is not billed. A ruleset that requires the three old names is satisfied by the skip, so require `<caller job> / check` instead.
- Lint and build keep going after a failure, so one run reports all three results as the separate jobs would. The final `Report` step fails the job if any of them failed, or if the documentation-only detection itself failed; a failed detection never skips anything, so the commands still run.
- Setup, checkout and installation happen once. The job bills the sum of its steps rounded up once, not each step.
- You lose separate check names and parallel wall time: the job takes about the sum of the three, not the longest.
- It is off by default and a `v2` input; `v1` rejects it. `enable-*`, `*-command`, `run-on-draft` and `docs-patterns` work as before. Each stage installs only what its separate job installed, and a call with every stage disabled sets up and installs nothing. The job does not persist checkout credentials differently from the separate jobs: the default applies.

## Full example with image build, release, and deploy

```yaml
name: pipeline

on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  push:
    branches: [main]
    tags: ["v*"]

permissions: {}

jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
    permissions:
      contents: read
    with:
      language: go

  security:
    uses: Sandtrapio/platform-pipeline/.github/workflows/security.yml@v1
    permissions:
      contents: read
    with:
      language: go

  build-image:
    needs: [ci, security]
    if: github.event_name == 'push'
    uses: Sandtrapio/platform-pipeline/.github/workflows/build-image.yml@v1
    with:
      image-name: ghcr.io/sandtrapio/infrabuilder
      push: true
    secrets: inherit
    permissions:
      contents: read
      packages: write
      id-token: write
      attestations: write

  release:
    needs: [ci, security]
    if: startsWith(github.ref, 'refs/tags/')
    uses: Sandtrapio/platform-pipeline/.github/workflows/release.yml@v1
    with:
      language: go
      create-github-release: true
      artifact-path: dist/
    permissions:
      contents: write

  deploy-staging:
    needs: [build-image]
    if: github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/')
    uses: Sandtrapio/platform-pipeline/.github/workflows/deploy.yml@v1
    with:
      environment: staging
      image-name: ghcr.io/sandtrapio/infrabuilder
      image-digest: ${{ needs.build-image.outputs.image-digest }}
      deploy-command: ./scripts/deploy.sh staging
    secrets: inherit
    permissions:
      contents: read
      packages: read

  deploy-production:
    needs: [build-image, deploy-staging]
    if: startsWith(github.ref, 'refs/tags/')
    uses: Sandtrapio/platform-pipeline/.github/workflows/deploy.yml@v1
    with:
      environment: production
      image-name: ghcr.io/sandtrapio/infrabuilder
      image-digest: ${{ needs.build-image.outputs.image-digest }}
      deploy-command: ./scripts/deploy.sh production
    secrets: inherit
    permissions:
      contents: read
      packages: read
```

> Note: a called workflow can never get more `GITHUB_TOKEN` permission than the **caller job** grants. With top-level `permissions: {}`, every caller job must grant what the called workflow requests, even plain `contents: read` for `ci` and `security`. Otherwise GitHub rejects the run at startup with "The nested job '…' is requesting 'contents: read', but is only allowed 'none'". Grant permissions only on the jobs that need them.

## Inputs / secrets / outputs contracts

### `ci.yml`

| Input | Required | Default | Notes |
|-------|----------|---------|-------|
| `language` | yes | — | `go` \| `node` \| `python` \| `generic` |
| `working-directory` | no | `.` | Monorepo path |
| `go-version` / `node-version` / `python-version` | no | see workflow | Toolchain |
| `package-manager` | no | `npm` | `npm` \| `pnpm` \| `yarn` |
| `enable-lint` / `enable-build` / `enable-unit-test` | no | `true` | Toggle jobs |
| `lint-command` / `build-command` / `test-command` | no | `""` | Overrides; required for `generic` |
| `run-on-draft` | no | `false` | Run on draft pull requests; see [Draft pull requests](#draft-pull-requests) |
| `skip-docs-only` | no | `false` | Skip the three jobs on documentation-only changes; see [Documentation-only changes](#documentation-only-changes) |
| `skip-docs-only-on-push` | no | `false` | Also skip on default-branch pushes; see [Documentation-only pushes](#documentation-only-pushes) |
| `docs-patterns` | no | `**/*.md` | Documentation globs, one per line |
| `single-job` | no | `false` | Run lint, build, tests and the documentation check as one job named `check`; see [One job per call](#one-job-per-call-fewer-billed-minutes) |

Secrets: none.

### `security.yml`

| Input | Required | Default | Notes |
|-------|----------|---------|-------|
| `enable-secrets` | no | `true` | Trivy secret scan job (`security / secrets`) |
| `enable-dependencies` | no | `false` | Opt-in Trivy dependency / vulnerability scan job (`security / dependencies`) |
| `enable-iac` | no | `true` | Toggle Checkov job |
| `language` / `enable-sast` | no | — | **Deprecated, ignored.** CodeQL SAST was removed (needs GitHub Advanced Security on private repos). Accepted only so existing callers stay valid; remove from callers. |
| `iac-directory` | no | `.` | Path for Checkov |
| `trivy-severity` | no | `CRITICAL,HIGH` | Severity filter |
| `fail-on-findings` | no | `true` | Soft-fail when false |
| `run-on-draft` | no | `false` | Run on draft pull requests; see [Draft pull requests](#draft-pull-requests) |

Secrets: none required. Jobs need only `contents: read`.

### `build-image.yml`

| Input / secret / output | Notes |
|-------------------------|-------|
| `image-name` (required) | e.g. `ghcr.io/sandtrapio/infrabuilder` |
| `push` | default `true` |
| `registry` | default `ghcr.io` |
| secrets `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` | optional; GHCR falls back to `github.actor` / `github.token` |
| `run-on-draft` | default `false`; see [Draft pull requests](#draft-pull-requests) |
| output `image-digest` | promote this across environments |
| output `image-tags` | applied tags |

### `deploy.yml`

| Input / secret | Notes |
|----------------|-------|
| `environment` (required) | GitHub Environment name |
| `deploy-command` | required unless `dry-run: true` |
| `image-name` / `image-digest` | promotion metadata |
| `artifact-name` | optional prior workflow artifact |
| secret `DEPLOY_CREDENTIALS` | optional opaque credential for your command |

### `release.yml`

| Input / output | Notes |
|----------------|-------|
| `language` (required) | packaging toolchain |
| `package-command` | override; required for `generic` |
| `artifact-path` | default `dist/` |
| `create-github-release` | tag-driven GitHub Release |
| output `artifact-name` | uploaded artifact name |

## Language support (initial)

| Language | Lint | Build | Unit test |
|----------|------|-------|-----------|
| `go` | golangci-lint | `go build` | `go test` |
| `node` | `lint` script | `build` script | `test` script |
| `python` | `ruff` | `compileall` / `build` | `pytest` |
| `generic` | custom commands required | custom | custom |

## What not to put in app repos

- Full copies of scanner / CI implementation YAML from this repo
- Unpinned `@main` references to shared workflows (except temporary testing)
- Rebuild-per-environment logic — pass digests into `deploy.yml` instead

## Copy-paste starters

See [examples/callers/](../examples/callers/) for per-workflow thin callers.
