# Versioning and consumer pin strategy

Consumers must pin reusable workflows so pipeline changes are intentional.

## Recommended pins

| Strategy | Example | When to use |
|----------|---------|-------------|
| Major floating tag | `@v2` | Default for most apps; receives compatible fixes. `@v1` is frozen and receives none |
| Immutable version tag | `@v1.2.0` | Stricter change control |
| Commit SHA | `@<full-sha>` | Maximum reproducibility / regulated environments |

Example:

```yaml
jobs:
  ci:
    uses: Sandtrapio/platform-pipeline/.github/workflows/ci.yml@v1
```

## How maintainers of this repo version releases

`v1` is frozen at `bfa08a4`. It has neither the draft pull request skip nor the docs-only skip. Releases from `main` are `v2`.

1. Land changes on `main` via PR.
2. Before moving `v2`, complete every release gate in the [changelog](../CHANGELOG.md) for the changes being released.
3. Tag releases:
   - `v2.x.y` for each release
   - Move floating major tag `v2` to the new release commit
4. Publish release notes describing breaking vs compatible changes.

### Suggested commands (repo admin)

```bash
# After merge to main
git checkout main && git pull origin main
git tag -a v2.0.0 -m "platform-pipeline v2.0.0"
git push origin v2.0.0

# Float major tag v2 to this release
git tag -f v2 'v2.0.0^{}'
git push origin v2 --force
```

> Forcing `v2` is intentional for a floating major. Do not move `v1`. Protect `main`; do not force-push commits on `main`.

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

- `ci`: `lint`, `build`, `unit-test` (and `changes`, which runs only with `skip-docs-only` or `run-only-patterns`; do not require it in a ruleset). A skipped job's `name:` is not evaluated, so these names must stay literal: with an expression, a skipped check is reported under the expression's text (`ci / inputs.test-job-name`)
- `security`: `secrets`, `dependencies`, `iac` (`sast` was removed in v1 because CodeQL cannot run on private repos without GitHub Advanced Security)
- `release`: `artifact`

## Private repository access

`platform-pipeline` is private. On this repository, **Settings → Actions → General → Access** is set to allow repositories in the Sandtrapio organization. That shares its workflows with every eligible private repository in the organization; individual repositories cannot be picked there. Public repositories cannot call them.

The caller's own Actions policy must also allow reusable workflows from this repository. The people who trigger a run need no direct read access here: GitHub gives the run a scoped token. Anyone who can read the caller's run logs, including outside collaborators, can see what the shared workflows print.
