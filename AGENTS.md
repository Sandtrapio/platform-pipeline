# platform-pipeline

This repository owns reusable GitHub Actions workflows. Consumer repositories own their thin callers and project settings.

- Read [PIPELINE_ENFORCEMENT.md](PIPELINE_ENFORCEMENT.md) for ownership and stable check names, [docs/CONSUMER_GUIDE.md](docs/CONSUMER_GUIDE.md) for caller inputs and permissions, and [docs/VERSIONING.md](docs/VERSIONING.md) for pinning and compatibility.
- Preserve the stable caller IDs and their check names. Keep caller permissions scoped per job and use the documented version pins.
- Review [.github/workflows/self-validate.yml](.github/workflows/self-validate.yml) when changing a workflow contract or its callers. Run `python3 -m unittest discover -s tests -v` when changing the scaffold.

## Adopting the pipeline in an existing repository

Read the consumer repository's instructions and inspect its existing workflows, build commands, and default branch.

- If it has no shared caller, suggest previewing `scripts/scaffold /path/to/consumer --language <language>` from a released checkout of this repository.
- If it already has CI, identify overlapping triggers and jobs. Use the scaffold preview to propose the edits in the existing workflow.
- If it already calls platform-pipeline, review its caller against the consumer guide.
- Review the proposed file before applying it. Use the [admin checklist](docs/MANUAL_CHECKLIST.md) to check private Actions access and verify the first PR run before requiring its checks in a ruleset.
