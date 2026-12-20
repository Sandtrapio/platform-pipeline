# Consumer guide — calling `stbulmer/platform-pipeline`

Application repositories (for example `infrabuilder`) should keep **thin workflow callers** that remotely invoke the reusable workflows in this repository.

## Prerequisites

1. Read access from the consumer repo to `stbulmer/platform-pipeline` (private Actions access).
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
  push:
    branches: [main]

permissions: {}

jobs:
  ci:
    uses: stbulmer/platform-pipeline/.github/workflows/ci.yml@v1
    permissions:
      contents: read
    with:
      language: go
      go-version: "1.27.x"

  security:
    uses: stbulmer/platform-pipeline/.github/workflows/security.yml@v1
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

## Full example with image build, release, and deploy

```yaml
name: pipeline

on:
  pull_request:
  push:
    branches: [main]
    tags: ["v*"]

permissions: {}

jobs:
  ci:
    uses: stbulmer/platform-pipeline/.github/workflows/ci.yml@v1
    permissions:
      contents: read
    with:
      language: go

  security:
    uses: stbulmer/platform-pipeline/.github/workflows/security.yml@v1
    permissions:
      contents: read
    with:
      language: go

  build-image:
    needs: [ci, security]
    if: github.event_name == 'push'
    uses: stbulmer/platform-pipeline/.github/workflows/build-image.yml@v1
    with:
      image-name: ghcr.io/stbulmer/infrabuilder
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
    uses: stbulmer/platform-pipeline/.github/workflows/release.yml@v1
    with:
      language: go
      create-github-release: true
      artifact-path: dist/
    permissions:
      contents: write

  deploy-staging:
    needs: [build-image]
    if: github.ref == 'refs/heads/main'
    uses: stbulmer/platform-pipeline/.github/workflows/deploy.yml@v1
    with:
      environment: staging
      image-name: ghcr.io/stbulmer/infrabuilder
      image-digest: ${{ needs.build-image.outputs.image-digest }}
      deploy-command: ./scripts/deploy.sh staging
    secrets: inherit

  deploy-production:
    needs: [build-image, deploy-staging]
    if: startsWith(github.ref, 'refs/tags/')
    uses: stbulmer/platform-pipeline/.github/workflows/deploy.yml@v1
    with:
      environment: production
      image-name: ghcr.io/stbulmer/infrabuilder
      image-digest: ${{ needs.build-image.outputs.image-digest }}
      deploy-command: ./scripts/deploy.sh production
    secrets: inherit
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

Secrets: none required. Jobs need only `contents: read`.

### `build-image.yml`

| Input / secret / output | Notes |
|-------------------------|-------|
| `image-name` (required) | e.g. `ghcr.io/stbulmer/infrabuilder` |
| `push` | default `true` |
| `registry` | default `ghcr.io` |
| secrets `REGISTRY_USERNAME` / `REGISTRY_PASSWORD` | optional; GHCR falls back to `github.actor` / `github.token` |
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
