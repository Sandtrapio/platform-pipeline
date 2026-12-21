# Local test quality check

`scripts/quality` says where the tests would not notice a defect. An agent runs it in the repository it is changing, before it commits. It covers Go, and lints Python tests.

**It is advisory.** Findings exit 0. No workflow runs it, no check depends on it, and nothing stops a commit that ignores it. The agent fixes each finding or says why not.

## Run it

On the bb host the command is `quality-check`: a link on `PATH` to a checkout of this repository that is used for nothing else and follows `main`. Set it up once:

```bash
git clone https://github.com/Sandtrapio/platform-pipeline /home/bb/tools/platform-pipeline
ln -s /home/bb/tools/platform-pipeline/scripts/quality /home/bb/.local/bin/quality-check
# update later
git -C /home/bb/tools/platform-pipeline pull --ff-only
```

Then run it from anywhere inside the repository to check. Elsewhere, run `scripts/quality` from a checkout instead.

```bash
quality-check                        # what differs from the default branch
quality-check --full                 # the whole repository
quality-check --json /tmp/q.json     # also write the result as JSON
```

| Option | Meaning |
| --- | --- |
| `--full` | Check the whole repository, not only the changes. |
| `--json FILE` | Write the result to `FILE`. Put it outside the repository, or it counts as a change. |
| `--timeout SECONDS` | Time limit for the run. Default 300. The Python lint runs first and its time is not taken from Go's, so a run with both can take up to twice as long. |
| `--lint-tags TAGS` | Comma-separated build tags for the linter, for example `integration,smoke`. |

"Changed" means every difference from the merge base with `origin/HEAD` (else `origin/main`, `origin/master`, `main`, `master`), including staged, unstaged and untracked files. The script does not fetch. The Python lint does not narrow to the changes: see [Python](#python).

## Python

Python gets lint only: Ruff's `PT` rules without `PT018`, on **every test file in the repository**, and every finding is reported, also one that was there before the change. It runs when Git lists a changed or untracked `.py` file, and with `--full`. A test file is `test_*.py`, `*_test.py`, `conftest.py` or anything under a `test` or `tests` directory. The test files are found by reading the working tree. Ignored files, submodules and other repositories inside this one are left out, and the repository's own Ruff settings are ignored.

The Python lint gives a result only if the pinned Ruff ran, every test file was checked, and every finding was understood, within the time limit. Otherwise it fails, with `null` findings. A file Ruff cannot be shown to have checked fails it: a name that is not UTF-8, an unreadable file, a named pipe, a link that does not lead to a file inside the repository, a file Ruff cannot parse, or anything Ruff writes to stderr. So does a finding for a rule that Ruff does not report as enabled for the run. A directory that cannot be read and is not ignored fails it even if Git lists no `.py` file, because a test file may be in it. Ruff reads the files and writes nothing, so no container, database or project dependency is involved. A failure here does not stop the Go checks.

**No mutation testing is run for Python.** The output says so; it never reports a count.

## What it needs

- Git and Python 3.9+.
- For Go: Go, and the two Go tools below.
- For a repository with Python test files: Ruff 0.17.8 on `PATH`: `curl -LsSf https://astral.sh/ruff/0.17.8/install.sh | sh`
- Gremlins 0.9.0: `go install github.com/go-gremlins/gremlins/cmd/gremlins@v0.9.0`
- golangci-lint 2.15.0: `go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.15.0`

The script looks on `PATH`, then where `go install` puts binaries (`go env GOBIN`, else `GOPATH/bin`). It never installs anything. If a tool is missing or at another version, it prints the install command and exits non-zero.

## Read the result

```text
age.go:4:13 LIVED CONDITIONALS_BOUNDARY: `return age >= 18` -> `return age > 18`
quality (changed since main): 1 survived, 1 killed, 0 not covered; usetesting: 0 findings
```

| Line | Meaning | What to do |
| --- | --- | --- |
| `LIVED` | The code was changed as shown and every test still passed. | Add a test that fails on the changed code, or say why the change makes no difference. |
| `NOT COVERED` | No test in the package runs this line. | Test it, or say why not. |
| `TIMED OUT`, `RUN TIMED OUT`, `NOT VIABLE`, `FLAKY` | No verdict for this mutant. | Read it as unknown, not as killed. |
| `usetesting` | A test uses `os` where `testing` cleans up for you. | Use the `t` method named in the message. |
| `ruff` | A `pytest` style rule, such as a `pytest.raises` too broad to mean anything. | Fix it, or say why not. |

| Summary says | Meaning | Exit |
| --- | --- | --- |
| counts | The checks ran. | 0 |
| `not run (...)` | There was nothing to do, such as no mutant on the changed lines, or the check is not done for that language. | 0 |
| `INCOMPLETE ... not available (tool)` | That tool is missing, broke or ran out of time. **This is not a clean result.** | 1 |
| `no Go or Python files changed` | Nothing to check. | 0 |

In the JSON report, `status` is `ok` or `failed`, and `checks.go.mutation`, `checks.go.usetesting`, `checks.python.mutation` and `checks.python.ruff` each have their own `status` (`ok`, `not_run` or `failed`). When both languages changed, the summary names each. `notes` lists the gaps. A count with no result is `null`, never `0`. If Git itself runs out of time, `checks` is empty and `status` is `failed`. There is no report if the script could not start, for example outside a Git repository, or if `--full` on Python 3.13 or older meets a tracked file that it cannot look up.

## Limits

These are about Go, except as said.

- Mutation runs each package's own untagged tests. It does not use `--integration`, `--cross-package` or build tags, so code that only integration or smoke tests exercise shows as `LIVED` or `NOT COVERED`.
- `--lint-tags` affects the linter only. Running tagged tests once per mutant can reach a real cluster or database.
- A file that build constraints leave out (a `//go:build` line or a name such as `_windows.go`) is named in the output as not mutated or not linted, and the summary counts these gaps. They exit 0: read them.
- A change to test files only, including a deleted test, runs no mutation, so a weakened test goes unnoticed until `--full`.
- Every changed `.go` file needs a `go.mod` above it, and the script checks each such module.
- Go files in `testdata`, `vendor` and directories starting with `.` or `_` are not checked, and are reported as a gap. Files whose own name starts with `.` or `_` are left out silently, because Go never compiles them.
- Lint findings are limited to changed lines. In a renamed file every line counts as changed.
- A changed file with a `//line` directive is reported as a gap: both tools then give positions that the changed lines cannot be matched against, so findings and mutants in it can be missed.
- A lint finding whose position is not a line of a file inside the repository is printed as a gap, with its message, and is not counted in the findings. The script opens no file outside the repository, so a changed link that points out of it is a gap too.
- The run executes the repository's tests in the working tree, so files those tests leave behind stay there. Check `git status` before committing.
- A `.gremlins.yaml` in the repository still applies. Its excluded files are reported as a gap, and a configured dry run fails. Mutator types it turns off are not reported.
- Mutation uses at most six workers with one CPU each.
- Python: only test files are linted. A `unittest` repository gets a `PT009` finding for every `self.assert...` call.
- Python: an edit that Git does not list, such as one to a file marked `assume-unchanged`, does not start the lint by itself.
- Python: one test file that cannot be checked fails the whole Python lint, as code that does not compile does for Go. That includes a malformed `# noqa` comment, which Ruff warns about on stderr.
