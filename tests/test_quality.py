import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest


QUALITY = Path(__file__).resolve().parents[1] / "scripts/quality"

# A fake external tool. It answers --version, records how it was called, writes its
# report where the real tool would, and then behaves as the test asked.
FAKE_TOOL = """#!{python}
import json, os, sys, time
from pathlib import Path

plan = json.loads(Path(__file__ + ".plan").read_text())
args = sys.argv[1:]
if "--version" in args:
    print(plan["version"])
    sys.exit(plan.get("version_exit", 0))
if "--show-settings" in args:
    print(plan.get("settings", "linter.rules.enabled = [\\n\\ta (PT011),\\n\\tb (PT012),\\n]"))
    sys.stderr.write(plan.get("settings_stderr", ""))
    sys.exit(plan.get("settings_exit", 0))
with open(__file__ + ".calls", "a") as calls:
    calls.write(json.dumps({{"args": args, "cwd": os.getcwd()}}) + "\\n")
print(plan.get("output", ""), flush=True)
sys.stderr.write(plan.get("stderr", ""))
sys.stderr.flush()
if plan.get("child"):
    import subprocess
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    Path(__file__ + ".child").write_text(str(child.pid))
time.sleep(plan.get("sleep", 0))
if plan.get("report") is not None:
    if "-o" in args:
        Path(args[args.index("-o") + 1]).write_text(json.dumps(plan["report"]))
    else:
        print(json.dumps(plan["report"]))
sys.exit(plan.get("exit", 0))
"""

# `go list` names the files the build ignores; each is given with the tags that would include it.
FAKE_GO = """#!{python}
import json, sys
from pathlib import Path

plan = json.loads(Path(__file__ + ".plan").read_text())
args = sys.argv[1:]
if args[0] == "env":
    print(plan["gobin"])
    print("/nowhere")
else:
    tags = args[args.index("-tags") + 1].split(",") if "-tags" in args else []
    for name, needed in plan["ignored"].items():
        if needed not in tags:
            print(Path.cwd() / name)
"""

SOURCE = "package fixture\n\nfunc Big(n int) bool {\n\treturn n > 10\n}\n"


def mutant(status, line=4, kind="CONDITIONALS_BOUNDARY", **extra):
    return {"type": kind, "status": status, "line": line, "column": 11, **extra}


def gremlins_report(*mutants, file="big.go"):
    return {"files": [{"file_name": file, "mutations": list(mutants)}] if mutants else []}


def lint_issue(file, line):
    return {"FromLinter": "usetesting", "Text": "use t.TempDir()",
            "Pos": {"Filename": file, "Line": line, "Column": 1}}


def ruff_finding(file, line, code="PT011", end=None):
    return {"filename": file, "location": {"row": line, "column": 1}, "end_location": {"row": end or line, "column": 2},
            "code": code, "message": "too broad"}


class Harness(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.repo = self.scratch / "consumer"
        self.repo.mkdir()
        self.tools = self.scratch / "tools"
        self.tools.mkdir()
        # Only git and the fakes are on PATH, so a real tool can never stand in.
        os.symlink(subprocess.check_output(["which", "git"], text=True).strip(), self.tools / "git")
        self.fake("gremlins", version="gremlins version 0.9.0 linux/amd64", report=gremlins_report(mutant("KILLED")))
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": []})
        self.fake_go()
        self.git("init", "--quiet", "--initial-branch=main")
        self.write("go.mod", "module example.com/fixture\n\ngo 1.27.0\n")
        self.commit()
        self.git("switch", "--quiet", "-c", "work")

    def git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            check=True, capture_output=True,
        )

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "change")

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def fake(self, name, **plan):
        path = self.tools / name
        path.write_text(FAKE_TOOL.format(python=sys.executable))
        path.chmod(0o755)
        (self.tools / f"{name}.plan").write_text(json.dumps(plan))

    def fake_go(self, gobin="", ignored=None):
        path = self.tools / "go"
        path.write_text(FAKE_GO.format(python=sys.executable))
        path.chmod(0o755)
        (self.tools / "go.plan").write_text(json.dumps({"gobin": str(gobin), "ignored": ignored or {}}))

    def calls(self, name):
        log = self.tools / f"{name}.calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def quality(self, *args, status=0, cwd=None, command=(), **options):
        report = self.scratch / "report.json"
        result = subprocess.run(
            [sys.executable, *command, str(QUALITY), "--json", str(report), *args],
            cwd=cwd or self.repo, env={**os.environ, "PATH": str(self.tools)},
            capture_output=True, text=True, timeout=60, **options,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        result.report = json.loads(report.read_text()) if report.exists() else None
        return result


class QualityTests(Harness):
    def test_surviving_mutant_is_reported_with_file_line_and_change(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0 linux/amd64", report=gremlins_report(
            mutant("LIVED", original="\treturn n > 10", mutated="\treturn n >= 10"),
            mutant("KILLED", kind="CONDITIONALS_NEGATION"),
        ))

        result = self.quality()

        self.assertIn(
            "big.go:4:11 LIVED CONDITIONALS_BOUNDARY: `return n > 10` -> `return n >= 10`", result.stdout
        )
        self.assertEqual(
            result.stdout.splitlines()[-1],
            "quality (changed since main): 1 survived, 1 killed, 0 not covered; usetesting: 0 findings",
        )
        mutation = result.report["checks"]["go"]["mutation"]
        self.assertEqual((mutation["survived"], mutation["killed"], mutation["not_covered"]), (1, 1, 0))
        self.assertEqual(
            [(m["file"], m["line"], m["status"]) for m in mutation["mutants"]], [("big.go", 4, "LIVED")]
        )

    def test_no_go_changes_says_so_without_needing_the_tools(self):
        self.write("notes.md", "words\n")
        (self.tools / "gremlins").unlink()
        (self.tools / "golangci-lint").unlink()

        result = self.quality()

        self.assertEqual(result.stdout, "quality (changed since main): no Go or Python files changed\n")
        self.assertEqual(result.report["status"], "ok")

    def test_missing_tool_is_named_and_is_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        (self.tools / "gremlins").unlink()

        result = self.quality(status=1)

        self.assertIn("gremlins is not installed", result.stdout)
        self.assertIn("go install github.com/go-gremlins/gremlins/cmd/gremlins@v0.9.0", result.stdout)
        self.assertEqual(
            result.stdout.splitlines()[-1],
            "quality (changed since main): INCOMPLETE; mutation: not available (gremlins); "
            "usetesting: 0 findings",
        )
        self.assertEqual(result.report["status"], "failed")
        mutation = result.report["checks"]["go"]["mutation"]
        self.assertEqual(mutation["status"], "failed")
        self.assertIsNone(mutation["survived"])

    def test_tool_at_another_version_is_refused(self):
        self.write("big.go", SOURCE)
        self.fake("golangci-lint", version="golangci-lint has version 2.1.0", report={"Issues": []})

        result = self.quality(status=1)

        self.assertIn("golangci-lint 2.1.0 is installed; this check needs 2.15.0", result.stdout)
        self.assertIn("usetesting: not available (golangci-lint)", result.stdout)
        self.assertEqual(self.calls("golangci-lint"), [])

    def assert_failed(self, check, tool, *args):
        result = self.quality(*args, status=1)
        self.assertIn("INCOMPLETE", result.stdout.splitlines()[-1])
        self.assertIn(f"not available ({tool})", result.stdout.splitlines()[-1])
        self.assertEqual(result.report["checks"]["go"][check]["status"], "failed")
        return result

    def test_crashing_mutation_tool_is_named_with_its_output(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", output="ERROR: coverage failed", exit=1)

        result = self.assert_failed("mutation", "gremlins")

        self.assertIn("gremlins exited 1", result.stdout)
        self.assertIn("ERROR: coverage failed", result.stdout)
        self.assertIsNone(result.report["checks"]["go"]["mutation"]["survived"])

    def test_mutation_tool_that_succeeds_without_a_report_failed(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0")

        self.assert_failed("mutation", "gremlins")

    def test_errored_mutants_are_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(mutant("ERRORED")))

        self.assert_failed("mutation", "gremlins")

    def test_crashing_linter_is_named(self):
        self.write("big.go", SOURCE)
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", output="panic: boom", exit=3)

        result = self.assert_failed("usetesting", "golangci-lint")

        self.assertIn("panic: boom", result.stdout)

    def test_code_the_linter_cannot_compile_is_not_a_finding(self):
        self.write("big.go", SOURCE)
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [
            {"FromLinter": "typecheck", "Text": "undefined: x", "Pos": {"Filename": "big.go", "Line": 4, "Column": 2}},
        ]})

        result = self.assert_failed("usetesting", "golangci-lint")

        self.assertIn("undefined: x", result.stdout)

    def test_lint_findings_are_listed_and_exit_zero(self):
        self.write("big_test.go", "package fixture\n" * 9)
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [
            {"FromLinter": "usetesting", "Text": "use t.TempDir()",
             "Pos": {"Filename": "big_test.go", "Line": 9, "Column": 10}},
        ]})

        result = self.quality()

        self.assertIn("big_test.go:9:10 usetesting: use t.TempDir()", result.stdout)
        self.assertIn("usetesting: 1 finding", result.stdout.splitlines()[-1])

    def test_lint_findings_are_limited_to_changed_lines_whatever_the_file_name(self):
        names = ["café_test.go", "two words_test.go"]
        for name in [*names, "old_test.go"]:
            self.write(name, "package fixture\n\n// old\n\n")
        self.commit()
        self.git("switch", "--quiet", "-C", "main")
        for name in names:
            self.write(name, "package fixture\n\n// old\n// new\n")
        self.git("add", names[0])
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [
            lint_issue(name, line) for name in [*names, "old_test.go"] for line in (3, 4)
        ]})

        findings = self.quality().report["checks"]["go"]["usetesting"]["findings"]

        self.assertEqual([(f["file"], f["line"]) for f in findings], [(names[0], 4), (names[1], 4)])

    def test_run_over_the_time_limit_names_the_tool_and_kills_its_processes(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", child=True, sleep=30)

        started = time.monotonic()
        result = self.assert_failed("mutation", "gremlins", "--timeout", "2")

        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("gremlins ran out of time (limit 2 seconds)", result.stdout)
        # The fast check finished before the limit, so its result is kept.
        self.assertIn("usetesting: 0 findings", result.stdout.splitlines()[-1])
        child = int((self.tools / "gremlins.child").read_text())
        with self.assertRaises(ProcessLookupError):
            for _ in range(50):
                os.kill(child, 0)
                time.sleep(0.1)

    def diff_base(self):
        args = self.calls("gremlins")[-1]["args"]
        return args[args.index("--diff") + 1]

    def head(self, ref="HEAD"):
        return subprocess.check_output(["git", "-C", str(self.repo), "rev-parse", ref], text=True).strip()

    def test_committed_changes_are_compared_with_the_remote_default_branch(self):
        self.git("update-ref", "refs/remotes/origin/trunk", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.write("big.go", SOURCE)
        self.commit()

        result = self.quality()

        self.assertIn("changed since origin/trunk", result.stdout)
        self.assertEqual(self.diff_base(), self.head("main"))

    def test_full_checks_unchanged_code_without_a_diff(self):
        self.write("big.go", SOURCE)
        self.commit()
        self.git("switch", "--quiet", "main")
        self.git("merge", "--quiet", "work")

        result = self.quality("--full")

        self.assertIn("quality (whole repository)", result.stdout)
        self.assertNotIn("--diff", self.calls("gremlins")[0]["args"])
        self.assertNotIn("--new-from-merge-base", self.calls("golangci-lint")[0]["args"])

    def test_only_test_files_changed_reports_mutation_as_not_run(self):
        self.write("big_test.go", "package fixture\n")

        result = self.quality()

        self.assertEqual(self.calls("gremlins"), [])
        self.assertIn("mutation: not run (only test files changed; use --full)", result.stdout)
        self.assertIsNone(result.report["checks"]["go"]["mutation"]["survived"])

    def test_each_changed_module_is_checked_and_paths_are_from_the_repository_root(self):
        self.write("svc/go.mod", "module example.com/svc\n")
        self.write("svc/big.go", SOURCE)
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(mutant("LIVED")))

        result = self.quality(cwd=self.repo / "svc")

        self.assertEqual(
            [Path(call["cwd"]) for call in self.calls("gremlins")], [self.repo, self.repo / "svc"]
        )
        self.assertIn("\nsvc/big.go:4:11 LIVED", result.stdout)
        self.assertIn("2 survived", result.stdout)

    def test_go_file_outside_any_module_is_not_a_clean_result(self):
        (self.repo / "go.mod").unlink()
        self.write("big.go", SOURCE)

        result = self.assert_failed("mutation", "gremlins")

        self.assertIn("no go.mod above big.go", result.stdout)

    def test_changed_files_that_gremlins_never_walked_are_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", exit=20, report=gremlins_report())

        result = self.assert_failed("mutation", "gremlins")

        self.assertIn("none of the changed files", result.stdout)

    def test_report_from_an_earlier_run_does_not_survive_a_crash(self):
        (self.scratch / "report.json").write_text('{"status": "ok"}')
        (self.repo / "plain").mkdir()
        outside = self.scratch / "plain"
        outside.mkdir()

        result = self.quality(status=1, cwd=outside)

        self.assertIsNone(result.report)
        self.assertIn("quality: git rev-parse failed", result.stderr)
        self.assertIn("not a git repository", result.stderr)

    def test_test_file_the_build_ignores_is_called_out_until_the_right_tag_is_given(self):
        self.write("e2e_test.go", "package fixture\n")
        self.fake_go(ignored={"e2e_test.go": "integration"})

        untagged = self.quality()
        wrong = self.quality("--lint-tags", "smoke")
        tagged = self.quality("--lint-tags", "integration")

        warning = "e2e_test.go is left out by build constraints, so it was not linted; see --lint-tags"
        for result in (untagged, wrong):
            self.assertIn(warning, result.stdout)
            self.assertIn("1 gap in what was checked", result.stdout.splitlines()[-1])
            self.assertEqual(result.report["notes"], [warning])
        self.assertEqual(tagged.report["notes"], [])
        args = self.calls("golangci-lint")[-1]["args"]
        self.assertEqual(args[args.index("--build-tags") + 1], "integration")

    def test_source_file_the_build_ignores_was_not_mutated(self):
        self.write("big.go", SOURCE)
        self.fake_go(ignored={"big.go": "extra"})

        result = self.quality("--lint-tags", "extra")

        self.assertEqual(result.report["notes"], ["big.go is left out by build constraints, so it was not mutated"])
        self.assertNotIn("--tags", self.calls("gremlins")[0]["args"])

    def test_files_excluded_by_the_repository_config_are_called_out(self):
        self.write("big.go", SOURCE)
        report = gremlins_report(mutant("KILLED"))
        report["config"] = {"unleash.exclude-files": ["gen.*"]}
        self.fake("gremlins", version="gremlins version 0.9.0", report=report)

        result = self.quality()

        self.assertIn(".gremlins.yaml excludes files from mutation: gen.*", result.stdout)

    def test_mutants_that_were_never_run_are_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(mutant("RUNNABLE")))

        result = self.assert_failed("mutation", "gremlins")

        self.assertIn("did not run 1 mutant", result.stdout)

    def test_deleting_a_test_is_a_go_change(self):
        self.write("big_test.go", "package fixture\n")
        self.commit()
        self.git("switch", "--quiet", "-C", "main")
        (self.repo / "big_test.go").unlink()

        result = self.quality()

        self.assertIn("mutation: not run (only test files changed; use --full)", result.stdout)

    def test_covered_change_has_no_survivors(self):
        self.write("big.go", SOURCE)

        result = self.quality()

        self.assertIn("0 survived, 1 killed, 0 not covered", result.stdout)
        self.assertEqual(result.report["checks"]["go"]["mutation"]["mutants"], [])

    def test_no_mutant_on_the_changed_lines_is_not_reported_as_zero_survivors(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(mutant("SKIPPED")))

        result = self.quality()

        self.assertIn("mutation: not run (no mutants on the changed lines)", result.stdout)
        self.assertNotIn("survived", result.stdout)
        self.assertIsNone(result.report["checks"]["go"]["mutation"]["survived"])

    def test_timed_out_mutant_is_listed_and_counted(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(
            mutant("TIMED OUT"), mutant("KILLED"),
        ))

        result = self.quality()

        self.assertIn("big.go:4:11 TIMED OUT CONDITIONALS_BOUNDARY", result.stdout)
        self.assertIn("1 killed, 0 not covered, 1 without a verdict", result.stdout)
        self.assertEqual(result.report["checks"]["go"]["mutation"]["no_verdict"], 1)

    def test_tool_in_the_go_bin_directory_is_found_without_being_on_path(self):
        self.write("big.go", SOURCE)
        gobin = self.scratch / "gobin"
        gobin.mkdir()
        for name in ("gremlins", "gremlins.plan"):
            (self.tools / name).rename(gobin / name)
        self.fake_go(gobin=gobin)

        result = self.quality()

        self.assertIn("1 killed", result.stdout)

    def test_report_that_cannot_be_read_as_results_is_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        entry = {"file_name": "big.go", "mutations": [mutant("UNKNOWN")]}
        for report in (
            {}, [], {"files": None}, {"files": [{}]}, {"files": [entry]},
            {"files": [{"file_name": "big.go", "mutations": [{"status": "LIVED"}]}]},
            {"files": [], "config": []},
        ):
            with self.subTest(report=report):
                self.fake("gremlins", version="gremlins version 0.9.0", report=report)
                result = self.assert_failed("mutation", "gremlins")
                self.assertIsNone(result.report["checks"]["go"]["mutation"]["survived"])

    def test_lint_output_that_cannot_be_read_as_findings_is_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        for report in ({}, [], {"Issues": False}, {"Issues": None}, {"Issues": [{}]}):
            with self.subTest(report=report):
                self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report=report)
                result = self.assert_failed("usetesting", "golangci-lint")
                self.assertIsNone(result.report["checks"]["go"]["usetesting"]["findings"])

    def test_mutant_that_is_not_viable_is_listed_and_counted(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(
            mutant("NOT VIABLE"), mutant("KILLED"),
        ))

        result = self.quality()

        self.assertIn("big.go:4:11 NOT VIABLE CONDITIONALS_BOUNDARY", result.stdout)
        self.assertIn("1 without a verdict", result.stdout)

    def test_deleting_the_last_module_reports_neither_check_as_run(self):
        self.write("big.go", SOURCE)
        self.commit()
        self.git("switch", "--quiet", "-C", "main")
        (self.repo / "go.mod").unlink()
        (self.repo / "big.go").unlink()

        result = self.quality()

        for name, field in (("mutation", "survived"), ("usetesting", "findings")):
            check = result.report["checks"]["go"][name]
            self.assertEqual((check["status"], check[field]), ("not_run", None))
        self.assertIn("Go files were deleted and no module is left to check", result.stdout)
        self.assertNotIn("0 findings", result.stdout)

    def assert_process_gone(self, pid):
        with self.assertRaises(ProcessLookupError):
            for _ in range(50):
                os.kill(pid, 0)
                time.sleep(0.1)

    def test_child_of_a_tool_that_has_already_exited_is_killed_at_the_time_limit(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", child=True)

        self.assert_failed("mutation", "gremlins", "--timeout", "2")

        self.assert_process_gone(int((self.tools / "gremlins.child").read_text()))

    def test_git_discovery_counts_against_the_time_limit(self):
        git = self.tools / "git"
        real = git.resolve()
        git.unlink()
        git.write_text(f"#!{sys.executable}\nimport os, sys, time\ntime.sleep(5)\n"
                       f"os.execv({str(real)!r}, ['git', *sys.argv[1:]])\n")
        git.chmod(0o755)

        started = time.monotonic()
        # As in a background job, which inherits SIGINT ignored.
        result = self.quality(
            "--full", "--timeout", "0.5", status=1,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
        )

        self.assertLess(time.monotonic() - started, 4)
        self.assertIn("git ran out of time (limit 0.5 seconds)", result.stdout)
        self.assertEqual(result.stdout.splitlines()[-1], "quality: INCOMPLETE; not available (git)")
        self.assertEqual(result.report["status"], "failed")

    def test_go_files_in_directories_the_tools_skip_are_a_gap(self):
        # Go compiles these when a package imports them.
        self.write("_util/util.go", "package util\n")
        self.write("testdata/h/h.go", "package h\n")

        result = self.quality()

        for name in ("_util/util.go", "testdata/h/h.go"):
            self.assertIn(f"{name} is in a directory that ./... skips, so it was not checked", result.stdout)
        self.assertEqual(
            result.stdout.splitlines()[-1],
            "quality (changed since main): no checkable Go or Python files changed; 2 gaps in what was checked, see above",
        )

    def test_lint_position_that_cannot_exist_is_not_a_clean_result(self):
        self.write("big.go", SOURCE)
        for file, line, column in (
            ("big.go", 0, 1), ("big.go", -1, 1), ("big.go", 4, -1),
        ):
            with self.subTest(file=file, line=line, column=column):
                issue = lint_issue(file, line)
                issue["Pos"]["Column"] = column
                self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [issue]})
                result = self.assert_failed("usetesting", "golangci-lint")
                self.assertIsNone(result.report["checks"]["go"]["usetesting"]["findings"])

    def lint_reports(self, *positions):
        self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [
            lint_issue(file, line) for file, line in positions
        ]})

    def unplaced(self, file, line):
        return (f"golangci-lint reported {file}:{line}, which is not a line of a file in this repository, "
                "so it could not be placed: use t.TempDir()")

    def test_lint_position_that_is_not_in_the_repository_is_named_not_dropped(self):
        # An unchanged file's directive explains nothing about another file's position.
        self.write("unrelated.go", "package fixture\n//line other.go:42\nconst A = 1\n")
        self.commit()
        self.git("switch", "--quiet", "-C", "main")
        self.write("new_test.go", "package fixture\n\n\n")
        self.git("add", "new_test.go")
        for file, line in (("new_test.go", 99), ("gone.go", 1)):
            with self.subTest(file=file):
                self.lint_reports((file, line))

                result = self.quality()

                self.assertEqual(result.report["notes"], [self.unplaced(file, line)])
                self.assertIn("1 gap in what was checked", result.stdout.splitlines()[-1])

    def test_changed_file_with_a_line_directive_is_a_gap(self):
        # Both tools then report positions that Git's changed lines cannot be matched against.
        for directive in ("//line big.go:123\n", "/*line pretend.go:123:1*/"):
            with self.subTest(directive=directive):
                self.write("big.go", SOURCE.replace("func", directive + "func"))
                self.fake("golangci-lint", version="golangci-lint has version 2.15.0", report={"Issues": [
                    lint_issue("pretend.go", 123),
                ]})

                result = self.quality()

                gap = "big.go has a //line directive, so changed lines in it may not have been checked"
                self.assertEqual(result.report["notes"], [self.unplaced("pretend.go", 123), gap])
                self.assertIn("2 gaps in what was checked", result.stdout.splitlines()[-1])
                self.assertEqual(self.quality("--full").report["notes"], [self.unplaced("pretend.go", 123)])

    def opened_by(self, *args):
        """Run quality under an audit hook; return the result and every file it opened itself."""
        log = self.scratch / "opened"
        hook = (
            "import os, runpy, sys\n"
            "log = open(sys.argv.pop(1), 'w')\n"
            "sys.addaudithook(lambda event, a: event == 'open' and not isinstance(a[0], int)"
            " and print(os.path.realpath(os.fsdecode(a[0])), file=log, flush=True))\n"
            "del sys.argv[0]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        result = self.quality(*args, command=("-c", hook, str(log)))
        return result, log.read_text().splitlines()

    def test_lint_position_outside_the_repository_is_never_opened(self):
        outside = self.scratch / "controlled.go"
        self.write("new_test.go", "package fixture\n")
        for exists in (True, False):
            if exists:
                outside.write_text("package fixture\n" * 200)
            else:
                outside.unlink()
            for reported in ("../controlled.go", str(outside)):
                with self.subTest(reported=reported, exists=exists):
                    self.lint_reports((reported, 123))

                    result, opened = self.opened_by()

                    self.assertNotIn(str(outside.resolve()), opened)
                    self.assertEqual(result.report["notes"], [self.unplaced(reported, 123)])

    def test_changed_link_to_a_file_outside_the_repository_is_not_opened(self):
        outside = self.scratch / "controlled.go"
        outside.write_text("package fixture\n")
        (self.repo / "link_test.go").symlink_to(outside)
        self.lint_reports(("link_test.go", 1))

        result, opened = self.opened_by()

        self.assertNotIn(str(outside.resolve()), opened)
        self.assertEqual(result.report["notes"], [
            self.unplaced("link_test.go", 1),
            "link_test.go links outside the repository, so it was not checked for //line directives",
        ])

    def test_mutant_reported_outside_the_repository_is_still_listed(self):
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0", report=gremlins_report(
            mutant("LIVED"), file=str(self.scratch / "elsewhere.go"),
        ))

        result = self.quality()

        self.assertIn("../elsewhere.go:4:11 LIVED", result.stdout)


class PythonTests(Harness):
    def setUp(self):
        super().setUp()
        self.ruff()

    def ruff(self, *findings, **plan):
        self.fake("ruff", **{"version": "ruff 0.17.8", "report": list(findings), **plan})

    def change(self):
        self.write("pkg/age.py", "def adult(age):\n    return age >= 18\n")
        self.write("tests/test_age.py", "def test_adult():\n    pass\n")

    def test_ruff_that_says_it_skipped_a_file_is_not_a_clean_result(self):
        self.change()
        self.ruff(stderr="warning: Failed to lint tests/test_age.py: stream did not contain valid UTF-8\n")

        result = self.quality(status=1)

        self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])
        self.assertIn("Failed to lint tests/test_age.py", result.stdout)

    def test_file_with_a_carriage_return_in_its_name_is_linted(self):
        self.write("tests/test_odd\rname.py", "a = 1\n")

        self.quality()

        args = self.calls("ruff")[0]["args"]
        self.assertEqual(args[args.index("--") + 1:], ["./tests/test_odd\rname.py"])

    def test_name_ruff_cannot_report_exactly_is_not_a_clean_result(self):
        # Ruff would report the second name as the first.
        self.write("test_\ufffd.py", "a = 1\n")
        self.write(os.fsdecode(b"test_\xff.py"), "a = 1\n")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.quality(*args, status=1)

                lint = result.report["checks"]["python"]["ruff"]
                self.assertEqual((lint["status"], lint["findings"]), ("failed", None))
                self.assertIn("name is not UTF-8", result.stdout)

    def test_diagnostic_span_that_is_not_in_the_file_is_not_a_clean_result(self):
        self.write("tests/test_age.py", "a = 1\nb = 2\n")
        name = str(self.repo.resolve() / "tests/test_age.py")
        spans = {
            "ends before it starts": ((2, 1), (0, 1)),
            "ends at an earlier column": ((2, 5), (2, 1)),
            "starts before the first line": ((0, 1), (1, 1)),
            "no column": ((1, 0), (1, 2)),
            "starts past the file": ((3, 1), (3, 2)),
            "ends past the file": ((1, 1), (10**12, 1)),
        }
        for case, ((row, column), (end_row, end_column)) in spans.items():
            with self.subTest(case=case):
                self.ruff({**ruff_finding(name, row), "location": {"row": row, "column": column},
                           "end_location": {"row": end_row, "column": end_column}})

                result = self.quality(status=1)

                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_lone_broken_test_link_is_not_a_clean_result(self):
        (self.repo / "tests").mkdir()
        os.symlink("nowhere.py", self.repo / "tests/test_bad.py")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.quality(*args, status=1)

                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_one_unchecked_test_file_leaves_no_result_for_the_others(self):
        outside = self.scratch / "outside.py"
        outside.write_text("x = 1\n")
        (self.scratch / "elsewhere").mkdir()
        unchecked = {
            "broken link": lambda path: os.symlink("nowhere.py", path),
            "link out of the repository": lambda path: os.symlink(outside, path),
            "link to a directory": lambda path: os.symlink(self.scratch / "elsewhere", path),
            "link to itself": lambda path: os.symlink(path.name, path),
        }
        if os.geteuid() != 0:
            unchecked["unreadable"] = lambda path: (path.write_text("x = 1\n"), path.chmod(0))
        self.write("tests/test_ok.py", "a = 1\n")
        for case, make in unchecked.items():
            make(self.repo / "tests/test_bad.py")
            for args in ((), ("--full",)):
                with self.subTest(case=case, args=args):
                    result = self.quality(*args, status=1)

                    lint = result.report["checks"]["python"]["ruff"]
                    self.assertEqual((lint["status"], lint["findings"]), ("failed", None))
                    self.assertIn("tests/test_bad.py", lint["reason"])
            (self.repo / "tests/test_bad.py").unlink()
        self.assertEqual(self.calls("ruff"), [])

    def test_diagnostic_on_an_unchanged_line_that_cannot_be_understood_is_not_a_clean_result(self):
        self.write("tests/test_age.py", "a = 1\nb = 2\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.write("tests/test_age.py", "a = 1\nb = 3\n")
        good = ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 1)
        at = lambda row, column: {"row": row, "column": column}
        broken = {
            "column past the line": {"location": at(1, 10**12), "end_location": at(1, 10**12 + 1)},
            "end column past the line": {"end_location": at(1, 7)},
            "row that is not a number": {"location": at(True, 1), "end_location": at(True, 2)},
            "column that is not a number": {"location": at(1, True)},
            "unknown rule": {"code": "PTgarbage"},
            "rule that does not exist": {"code": "PT999"},
            "rule that is turned off": {"code": "PT018"},
            "rule that is not text": {"code": None},
        }
        for case, change in broken.items():
            with self.subTest(case=case):
                self.ruff({**good, **change})

                result = self.quality(status=1)

                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    @unittest.skipIf(os.geteuid() == 0, "root can open any directory")
    def test_directory_that_cannot_be_opened_is_not_a_clean_result(self):
        hidden = self.repo / "tests"
        hidden.mkdir()
        self.addCleanup(hidden.chmod, 0o755)
        for case in ("untracked", "staged"):
            self.write("tests/test_hidden.py", "a = 1\n")
            if case == "staged":
                self.git("add", "tests")
            hidden.chmod(0)
            for args in ((), ("--full",)):
                with self.subTest(case=case, args=args):
                    (self.scratch / "report.json").unlink(missing_ok=True)

                    result = self.quality(*args, status=1)

                    # With --full, the file list that Go shares stops on a tracked file it cannot look up.
                    # From Python 3.14 is_file() no longer raises there, and the run goes on.
                    if case == "staged" and args and sys.version_info < (3, 14):
                        self.assertIsNone(result.report)
                        self.assertIn("tests/test_hidden.py", result.stderr)
                        continue
                    lint = result.report["checks"]["python"]["ruff"]
                    self.assertEqual((lint["status"], lint["findings"]), ("failed", None))
                    self.assertIn("tests", lint["reason"])
            hidden.chmod(0o755)

    def test_line_ending_warning_from_git_is_not_a_missing_file(self):
        self.write("tests/test_age.py", "a = 1\n")
        self.commit()
        self.git("config", "core.autocrlf", "true")
        self.write("tests/test_age.py", "a = 2\n")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                self.quality(*args)

    def test_link_to_a_directory_is_not_go_source(self):
        self.write("tests/test_ok.py", "a = 1\n")
        os.symlink("tests", self.repo / "alias.go")

        result = self.quality("--full")

        self.assertEqual(list(result.report["checks"]), ["python"])

    def test_directory_that_replaces_a_deleted_test_file_is_not_a_test_file(self):
        self.write("test_api.py", "a = 1\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        (self.repo / "test_api.py").unlink()
        self.write("test_api.py/test_ok.py", "a = 1\n")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                self.quality(*args)

                args_given = self.calls("ruff")[-1]["args"]
                self.assertEqual(args_given[args_given.index("--") + 1:], ["./test_api.py/test_ok.py"])

    def test_test_file_that_git_leaves_out_of_its_lists_without_a_word_is_still_linted(self):
        self.write("tests/test_left_out.py", "a = 1\n")
        real = os.readlink(self.tools / "git")
        (self.tools / "git").unlink()
        (self.tools / "git").write_text(
            f'#!/bin/sh\ncase "$*" in *--ignored*) ;; *--others*) exit 0;; esac\nexec {real} "$@"\n'
        )
        (self.tools / "git").chmod(0o755)
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                self.quality(*args)

                given = self.calls("ruff")[-1]["args"]
                self.assertEqual(given[given.index("--") + 1:], ["./tests/test_left_out.py"])

    @unittest.skipIf(os.geteuid() == 0, "root can open any directory")
    def test_ignored_directory_is_not_opened(self):
        self.write(".gitignore", "data/\n")
        self.write("data/test_x.py", "a = 1\n")
        self.write("tests/test_age.py", "a = 1\n")
        (self.repo / "data").chmod(0)
        self.addCleanup((self.repo / "data").chmod, 0o755)

        self.quality()

        given = self.calls("ruff")[0]["args"]
        self.assertEqual(given[given.index("--") + 1:], ["./tests/test_age.py"])

    def test_broken_go_link_is_left_out_of_the_whole_repository_as_on_main(self):
        self.write("tests/test_ok.py", "a = 1\n")
        os.symlink("nowhere", self.repo / "gone.go")

        result = self.quality("--full")

        self.assertEqual(list(result.report["checks"]), ["python"])

    def test_only_a_rule_that_this_ruff_says_is_enabled_is_accepted(self):
        self.change()
        name = str(self.repo.resolve() / "tests/test_age.py")
        enabled = "linter.rules.enabled = [\n\ta-rule (PT011),\n]\nlinter.rules.should_fix = [\n\tother (PT012),\n]\n"
        refused = {
            "not among the enabled": {"settings": enabled, "report": [ruff_finding(name, 2, "PT012")]},
            "no list of rules": {"settings": "Resolved settings", "report": []},
            "empty list of rules": {"settings": "linter.rules.enabled = [\n]\n", "report": []},
            "settings that failed": {"settings_exit": 2, "report": []},
        }
        for case, plan in refused.items():
            with self.subTest(case=case):
                self.ruff(**plan)

                result = self.quality(status=1)

                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_finding_in_an_edit_that_git_is_told_to_overlook_is_listed(self):
        self.write("tests/test_age.py", "a = 1\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.ruff(ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 1))
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag=flag):
                self.git("update-index", f"--{flag}", "tests/test_age.py")
                self.write("tests/test_age.py", "a = 2\n")

                result = self.quality()

                self.assertIn("tests/test_age.py:1:1 ruff: PT011", result.stdout)
                self.git("update-index", f"--no-{flag}", "tests/test_age.py")
                self.git("checkout", "--quiet", "tests/test_age.py")

    def test_directory_named_git_does_not_make_another_repository_of_its_parent(self):
        (self.repo / "tests/unit/.git").mkdir(parents=True)
        self.write("tests/unit/test_a.py", "a = 1\n")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                self.quality(*args)

                given = self.calls("ruff")[-1]["args"]
                self.assertEqual(given[given.index("--") + 1:], ["./tests/unit/test_a.py"])

    def test_files_of_another_repository_are_not_linted(self):
        self.write("tests/test_a.py", "a = 1\n")
        for nested in ("vendored", "module"):
            self.write(f"{nested}/test_theirs.py", "a = 1\n")
            self.git("init", "--quiet", nested)
        self.git("-C", "module", "add", "-A")
        self.git("-C", "module", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--quiet", "-m", "i")
        commit = subprocess.check_output(["git", "-C", self.repo / "module", "rev-parse", "HEAD"], text=True).strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{commit},module")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                self.quality(*args)

                given = self.calls("ruff")[-1]["args"]
                self.assertEqual(given[given.index("--") + 1:], ["./tests/test_a.py"])

    def test_unchanged_test_files_are_not_taken_for_changed(self):
        cases = {
            "committed with CRLF, then converted on commit": ("tests/test_a.py", b"a = 1\r\n"),
            "name that is not UTF-8": (os.fsdecode(b"tests/test_\xe9.py"), b"a = 1\n"),
            "carriage return in the name": ("tests/test_a\rb.py", b"a = 1\n"),
        }
        (self.repo / "tests").mkdir()
        for case, (name, content) in cases.items():
            (self.repo / name).write_bytes(content)
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.git("config", "core.autocrlf", "true")

        result = self.quality()

        self.assertEqual(self.calls("ruff"), [], result.stdout)
        self.assertIn("no Go or Python files changed", result.stdout)

    def test_pipe_in_place_of_a_test_file_is_not_opened(self):
        self.write("test_hang.py", "a = 1\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        (self.repo / "test_hang.py").unlink()
        os.mkfifo(self.repo / "test_hang.py")
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.quality("--timeout", "10", *args, status=1)

                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_warning_while_ruff_lists_its_rules_is_not_a_clean_result(self):
        self.change()
        self.ruff(settings_stderr="warning: could not load settings\n")

        result = self.quality(status=1)

        self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def assert_no_mutation_claim(self, result):
        mutation = result.report["checks"]["python"]["mutation"]
        self.assertEqual(mutation["status"], "not_run")
        for field in ("survived", "killed", "not_covered", "no_verdict", "mutants"):
            self.assertIsNone(mutation[field])
        self.assertIn("mutation: not run (not done for Python)", result.stdout)
        self.assertNotIn("survived", result.stdout)

    def test_lint_finding_is_listed_exits_zero_and_mutation_is_not_claimed(self):
        self.change()
        self.ruff(ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 2))

        result = self.quality()

        self.assertIn("tests/test_age.py:2:1 ruff: PT011 too broad", result.stdout)
        self.assertEqual(
            result.stdout.splitlines()[-1],
            "quality (changed since main): mutation: not run (not done for Python); ruff: 1 finding",
        )
        self.assert_no_mutation_claim(result)

    def test_ruff_gets_the_changed_test_files_and_the_pt_rules_without_pt018(self):
        self.write("tests/test_old.py", "x = 1\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.change()
        self.write("conftest.py", "")
        self.write("pkg/age_test.py", "")

        self.quality()

        args = self.calls("ruff")[0]["args"]
        # With ./ in front, Ruff cannot take a path that starts with @ for a file of arguments.
        self.assertEqual(args[args.index("--") + 1:], ["./conftest.py", "./pkg/age_test.py", "./tests/test_age.py"])
        for option, value in (("--select", "PT"), ("--ignore", "PT018")):
            self.assertEqual(args[args.index(option) + 1], value)
        self.assertIn("--isolated", args)
        self.assertIn("--no-cache", args)

    def test_lint_findings_are_limited_to_changed_lines(self):
        self.write("tests/test_age.py", "a = 1\nb = 2\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.write("tests/test_age.py", "a = 1\nb = 3\n")
        name = str(self.repo.resolve() / "tests/test_age.py")
        self.ruff(ruff_finding(name, 1), ruff_finding(name, 2))

        result = self.quality()

        self.assertIn("tests/test_age.py:2:1", result.stdout)
        self.assertNotIn("tests/test_age.py:1:1", result.stdout)

    def test_source_only_change_needs_no_ruff_and_reports_nothing_as_zero(self):
        (self.tools / "ruff").unlink()
        self.write("pkg/age.py", "x = 1\n")

        result = self.quality()

        self.assert_no_mutation_claim(result)
        self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])
        self.assertIn("ruff: not run (no test files changed)", result.stdout)

    def test_ruff_that_did_not_run_is_not_a_clean_result(self):
        self.change()
        name = str(self.repo.resolve() / "tests/test_age.py")
        broken = {
            "not installed": None,
            "another version": {"version": "ruff 0.1.0"},
            "no version": {"version": "something"},
            "release candidate": {"version": "ruff 0.17.8rc1"},
            "build after the release": {"version": "ruff 0.17.8+3 (abc1234 2026-01-01)"},
            "version check that failed": {"version_exit": 2},
            "crashed": {"exit": 2},
            "not JSON": {"report": None, "output": "boom"},
            "not findings": {"report": [{"code": "PT011"}]},
            "file it cannot parse": {"report": [ruff_finding(name, 1, code="invalid-syntax")]},
            "file it was not given": {"report": [ruff_finding("/etc/passwd", 1)]},
        }
        for case, plan in broken.items():
            with self.subTest(case=case):
                if plan is None:
                    (self.tools / "ruff").unlink()
                else:
                    self.ruff(**plan)

                result = self.quality(status=1)

                lint = result.report["checks"]["python"]["ruff"]
                self.assertEqual(lint["status"], "failed")
                self.assertIsNone(lint["findings"])
                self.assertIn("INCOMPLETE", result.stdout.splitlines()[-1])
                self.assertIn("ruff: not available (ruff)", result.stdout.splitlines()[-1])

    def test_ruff_over_the_time_limit_is_not_a_clean_result(self):
        self.change()
        self.ruff(sleep=30)

        result = self.quality("--timeout", "2", status=1)

        self.assertIn("ran out of time", result.stdout)
        self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_results_processed_past_the_time_limit_are_not_a_clean_result(self):
        self.change()
        self.ruff(ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 1))
        # Ruff is in time. Reading its answer, which is made slow here, is not.
        slow = (
            "import json, runpy, sys, time; read = json.loads; "
            "json.loads = lambda *a, **k: (time.sleep(4), read(*a, **k))[1]; "
            "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.quality("--timeout", "3", *args, status=1, command=("-c", slow))

                self.assertIn("ran out of time", result.stdout)
                self.assertIsNone(result.report["checks"]["python"]["ruff"]["findings"])

    def test_slow_mutation_run_cannot_cost_the_python_lint_result(self):
        self.change()
        self.write("big.go", SOURCE)
        self.fake("gremlins", version="gremlins version 0.9.0 linux/amd64", sleep=30)

        result = self.quality("--timeout", "3", status=1)

        self.assertEqual(result.report["checks"]["python"]["ruff"]["findings"], [])
        self.assertEqual(result.report["checks"]["go"]["mutation"]["status"], "failed")

    def test_finding_that_spans_a_changed_line_is_listed(self):
        self.write("tests/test_age.py", "a = 1\nb = 2\nc = 3\n")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        self.write("tests/test_age.py", "a = 1\nb = 2\nc = 4\n")
        self.ruff(ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 1, "PT012", end=3))

        result = self.quality()

        self.assertIn("tests/test_age.py:1:1 ruff: PT012", result.stdout)

    def test_git_failing_while_findings_are_placed_is_named_as_git(self):
        self.write("tests/test_age.py", "a = 1\n")
        self.ruff(ruff_finding(str(self.repo.resolve() / "tests/test_age.py"), 1))
        self.commit()
        real = os.readlink(self.tools / "git")
        (self.tools / "git").unlink()
        (self.tools / "git").write_text(
            f'#!/bin/sh\ncase "$*" in *--unified=0*) echo broken >&2; exit 1;; esac\nexec {real} "$@"\n'
        )
        (self.tools / "git").chmod(0o755)

        result = subprocess.run(
            [sys.executable, str(QUALITY)], cwd=self.repo, env={**os.environ, "PATH": str(self.tools)},
            capture_output=True, text=True, timeout=60,
        )

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("git diff failed: broken", result.stderr)
        self.assertNotIn("0 findings", result.stdout)

    def test_deleting_python_files_is_reported_as_nothing_to_run(self):
        self.write("tests/test_old.py", "")
        self.commit()
        self.git("branch", "--quiet", "--force", "main", "HEAD")
        (self.repo / "tests/test_old.py").unlink()

        result = self.quality()

        self.assertIn("ruff: not run (no test files changed)", result.stdout)
        self.assert_no_mutation_claim(result)

    def test_both_languages_are_named_in_the_summary(self):
        self.change()
        self.write("big.go", SOURCE)

        result = self.quality()

        self.assertIn("go: 0 survived, 1 killed", result.stdout)
        self.assertIn("python: mutation: not run", result.stdout)


@unittest.skipUnless(shutil.which("ruff"), "needs Ruff on PATH")
class RealRuffTests(unittest.TestCase):
    TEST = (
        "import pytest\n\n\ndef test_type():\n    with pytest.raises(ValueError):\n        int('x')\n\n\n"
        "def test_both():\n    assert 1 and 2\n"
    )

    def lint(self, files, *args):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", repo, *identity, "commit", "--quiet", "--allow-empty", "-m", "i"], check=True)
            Path(repo, "tests").mkdir()
            for name, content in files.items():
                Path(repo, "tests", name).write_bytes(content)
            return subprocess.run([str(QUALITY), *args], cwd=repo, capture_output=True, timeout=300)

    BROAD = b'import pytest\ndef test_x():\n    with pytest.raises(ValueError):\n        int("x")\n'

    def test_file_ruff_cannot_read_is_not_a_clean_result(self):
        files = {"test_ok.py": b"def test_ok():\n    pass\n", "test_latin.py": b"# coding: latin-1\n# caf\xe9\n" + self.BROAD}
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.lint(files, *args)

                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(b"ruff: not available", result.stdout)

    def test_finding_in_a_file_with_a_carriage_return_in_its_name_is_listed(self):
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.lint({"test_odd\rname.py": self.BROAD}, *args)

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(b"PT011", result.stdout)
                self.assertIn(b"ruff: 1 finding", result.stdout)

    def test_finding_is_listed_where_git_cannot_say_which_line_changed(self):
        with tempfile.TemporaryDirectory() as repo:
            git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            test = Path(repo, "test_cr.py")
            # Ruff counts four lines here and Git one.
            test.write_bytes(self.BROAD.replace(b"\n", b"\r"))
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "--quiet", "-m", "i"], check=True)
            test.write_bytes(test.read_bytes().replace(b'int("x")', b'int("y")'))

            result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, timeout=300)

            self.assertIn(b"ruff: 1 finding", result.stdout, result.stderr)

    def test_name_that_is_not_utf8_is_not_a_clean_result(self):
        for args in ((), ("--full",)):
            with self.subTest(args=args):
                result = self.lint({"test_\ufffd.py": b"a = 1\n", os.fsdecode(b"test_\xff.py"): self.BROAD}, *args)

                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertNotIn(b"ruff: 0 findings", result.stdout)

    def test_finding_in_a_changed_symlink_is_listed(self):
        with tempfile.TemporaryDirectory() as repo:
            git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            Path(repo, "a.py").write_bytes(b"a = 1\n")
            Path(repo, "b.py").write_bytes(self.BROAD)
            Path(repo, "test_link.py").symlink_to("a.py")
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "--quiet", "-m", "i"], check=True)
            Path(repo, "test_link.py").unlink()
            Path(repo, "test_link.py").symlink_to("b.py")

            result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, timeout=300)

            self.assertIn(b"ruff: 1 finding", result.stdout, result.stderr)

    def test_broad_raises_is_found_composite_assertion_is_not_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", repo, *identity, "commit", "--quiet", "--allow-empty", "-m", "i"], check=True)
            Path(repo, "tests").mkdir()
            Path(repo, "tests/test_age.py").write_text(self.TEST)
            result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("tests/test_age.py:5:24 ruff: PT011", result.stdout)
            self.assertNotIn("PT018", result.stdout)
            self.assertEqual(sorted(os.listdir(repo)), [".git", "tests"])


@unittest.skipUnless(
    shutil.which("gremlins") and shutil.which("golangci-lint"), "needs Gremlins and golangci-lint on PATH"
)
class RealToolTests(unittest.TestCase):
    CODE = "package fx\n\nfunc Adult(age int) bool {\n\treturn age >= 18\n}\n"
    TEST = """package fx

import "testing"

func TestAdult(t *testing.T) {{
\tfor age, want := range map[int]bool{{{cases}}} {{
\t\tif Adult(age) != want {{
\t\t\tt.Errorf("Adult(%d)", age)
\t\t}}
\t}}
}}
"""

    def quality(self, cases):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", repo, *identity, "commit", "--quiet", "--allow-empty", "-m", "i"], check=True)
            Path(repo, "go.mod").write_text("module example.com/fx\n\ngo 1.27.0\n")
            Path(repo, "age.go").write_text(self.CODE)
            Path(repo, "age_test.go").write_text(self.TEST.format(cases=cases))
            result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

    def test_weak_test_leaves_a_survivor(self):
        output = self.quality("30: true")
        self.assertIn("age.go:4:13 LIVED CONDITIONALS_BOUNDARY: `return age >= 18` -> `return age > 18`", output)

    def test_lint_findings_in_files_with_unusual_names_are_not_lost(self):
        names = ["caf\u00e9_test.go", "two words_test.go"]
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            Path(repo, "go.mod").write_text("module example.com/fx\n\ngo 1.27.0\n")
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
            subprocess.run(["git", "-C", repo, *identity, "commit", "--quiet", "-m", "i"], check=True)
            for number, name in enumerate(names):
                Path(repo, name).write_text(
                    'package fx\n\nimport (\n\t"os"\n\t"testing"\n)\n\n'
                    f'func TestAdded{number}(t *testing.T) {{ os.Setenv("x", "y") }}\n'
                )
            for state in ("untracked", "staged"):
                if state == "staged":
                    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
                with self.subTest(state=state):
                    result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, text=True, timeout=300)
                    for name in names:
                        self.assertIn(f"{name}:8:", result.stdout, result.stderr)

    def test_line_directive_never_gives_a_clean_result(self):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "--quiet", "--initial-branch=main", repo], check=True)
            Path(repo, "go.mod").write_text("module example.com/fx\n\ngo 1.27.0\n")
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
            subprocess.run(["git", "-C", repo, *identity, "commit", "--quiet", "-m", "i"], check=True)
            for target in ("new_test.go:123", "pretend.go:123"):
                with self.subTest(target=target):
                    Path(repo, "new_test.go").write_text(
                        f'package fx\n\nimport (\n\t"os"\n\t"testing"\n)\n\n//line {target}\n'
                        'func TestAdded(t *testing.T) { os.Setenv("x", "y") }\n'
                    )
                    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
                    result = subprocess.run([str(QUALITY)], cwd=repo, capture_output=True, text=True, timeout=300)
                    self.assertIn("new_test.go has a //line directive", result.stdout, result.stderr)
                    self.assertIn("in what was checked", result.stdout.splitlines()[-1])

    def test_thorough_test_leaves_none(self):
        self.assertIn("0 survived, 2 killed, 0 not covered", self.quality("17: false, 18: true, 19: true"))


if __name__ == "__main__":
    unittest.main()
