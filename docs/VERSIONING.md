# Versioning and consumer pin strategy

Consumers must pin reusable workflows so pipeline changes are intentional.

## Recommended pins

| Strategy | Example | When to use |
|----------|---------|-------------|
| Major floating tag | `@v1` | Default for most apps; receives compatible fixes |
| Immutable version tag | `@v1.2.0` | Stricter change control |
| Commit SHA | `@<full-sha>` | Maximum reproducibility / regulated environments |

Example:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
```

## How maintainers of this repo version releases

**Required before any production consumer adoption:** publish at least one `v1.x.y` tag and float `v1`. Until that exists, consumers have no supported pin.

1. Land changes on `main` via PR.
2. Before moving `v1`, complete every release gate in the [changelog](../CHANGELOG.md) for the changes being released.
3. Tag releases:
   - `v1.x.y` for each release
   - Move floating major tag `v1` to the new release commit
4. Publish release notes describing breaking vs compatible changes.

### Suggested commands (repo admin)

```bash
# After merge to main
git checkout main && git pull origin main
git tag -a v1.0.0 -m "platform-pipeline v1.0.0"
git push origin v1.0.0

# Float major tag v1 to this release
git tag -f v1 v1.0.0
git push origin v1 --force
```

> Forcing `v1` is intentional for a floating major. Protect `main`; do not force-push commits on `main`.

## Compatibility policy (v1)

**Compatible (no major bump):**

- Bug fixes, scanner version bumps, documentation
- New optional inputs with safe defaults
- New optional jobs behind `enable-*` flags defaulting to current behavior

**Breaking (requires v2 or coordinated consumer update):**

- Renaming jobs (breaks required status checks)
- Removing / renaming required inputs
- Changing default fail behavior in a way that breaks green pipelines unexpectedly without a flag
- Tightening permissions so previously working secret/token flows fail
- Changing which events a job runs on by default, such as skipping draft pull requests

## Stable check names are part of the API

Do not rename these job `name:` values without a major version and consumer migration:

- `ci`: `lint`, `build`, `unit-test` (and `changes`, which runs only with `skip-docs-only`; do not require it in a ruleset)
- `security`: `secrets`, `dependencies`, `iac` (`sast` was removed in v1 because CodeQL cannot run on private repos without GitHub Advanced Security)
- `release`: `artifact`

## Private repository access

`platform-pipeline` is private. Callers can use `uses: Sandtrapio/platform-pipeline/...` only if:

1. The calling repository is allowed to access Actions/workflows in this repository, and
2. The actor/token running the workflow can read this repository.

For a personal account private repo, ensure consumer repos under the same owner (or collaborators with access) can read `platform-pipeline`. For an organization, configure **Actions → General → Access** on this repository to allow other repositories to use its workflows.
