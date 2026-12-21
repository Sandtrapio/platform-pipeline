"""Documentation-only detection in ci.yml, run as written against real Git repositories.

The script of the `changes` job is read out of the workflow and executed the way a
consumer run executes it: a checkout as the working directory, the runner's
environment and event payload as input, and `GITHUB_OUTPUT` as the result.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

from test_draft_gate import block, workflow_lines


def detector_script():
    steps = block(workflow_lines("ci"), "jobs", "changes", "steps")
    body = steps[steps.index("        run: |") + 1:]
    return textwrap.dedent("\n".join(body))


class Repository:
    """A consumer repository with a base commit on main."""

    def __init__(self, test):
        scratch = tempfile.TemporaryDirectory()
        test.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "consumer"
        self.scratch = Path(scratch.name)
        self.root.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    def commit(self, changes):
        """Commit a mapping of path to new content, where None deletes the path."""
        for name, content in changes.items():
            path = self.root / name
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def pull_request(self, *commits):
        """Check out the merge commit of a branch with these commits, as Actions does."""
        base = self.git("rev-parse", "main")
        self.git("checkout", "--quiet", "-b", "topic")
        for changes in commits:
            head = self.commit(changes)
        self.git("checkout", "--quiet", "--detach", base)
        self.git("merge", "--quiet", "--no-ff", "-m", "merge", "topic")
        return {"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}

    def detect(self, event_name, event, patterns="**/*.md", ref="refs/heads/main", checkout=None,
               run_only="", output_name="docs-only"):
        """Run the detector and return one of its outputs, or None if it wrote none."""
        checkout = checkout or self.root
        script, payload, output = (
            self.scratch / name for name in ("detect.py", "event.json", "output")
        )
        script.write_text(detector_script())
        payload.write_text(json.dumps(event))
        output.write_text("")
        sha = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        self.result = subprocess.run(
            [sys.executable, "-I", str(script)],
            cwd=checkout,
            capture_output=True,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.scratch),
                "GITHUB_EVENT_NAME": event_name,
                "GITHUB_EVENT_PATH": str(payload),
                "GITHUB_SHA": sha,
                "GITHUB_REF": ref,
                "GITHUB_OUTPUT": str(output),
                "DOCS_PATTERNS": patterns,
                "RUN_ONLY_PATTERNS": run_only,
            },
        )
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        return values.get(output_name)


class PullRequestTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repository(self)
        self.repo.commit({"README.md": "readme\n", "app.py": "print(1)\n"})

    def detect(self, *commits, **options):
        return self.repo.detect("pull_request", self.repo.pull_request(*commits), **options)

    def test_markdown_at_the_root_and_in_folders_is_documentation(self):
        self.assertEqual(
            self.detect({"README.md": "new\n", "docs/deep/guide.md": "guide\n"}), "true"
        )

    def test_a_code_change_in_an_earlier_commit_runs_ci(self):
        self.assertEqual(
            self.detect({"app.py": "print(2)\n"}, {"README.md": "new\n"}), "false"
        )

    def test_both_sides_of_a_rename_count(self):
        for old, new in (("app.py", "app.md"), ("README.md", "readme.py")):
            with self.subTest(old=old, new=new):
                self.setUp()
                content = (self.repo.root / old).read_text()
                self.assertEqual(self.detect({old: None, new: content}), "false")

    def test_any_path_under_github_runs_ci(self):
        for path in (".github/NOTES.md", ".github/workflows/ci.yml", "sub/.github/a.md"):
            with self.subTest(path=path):
                self.setUp()
                self.assertEqual(self.detect({path: "x\n", "README.md": "new\n"}), "false")

    def test_consumers_choose_the_documentation_patterns(self):
        cases = [
            # changed path, patterns, documentation?
            ("content/post.md", "*.md\ndocs/**/*.md", "false"),
            ("docs/a/b.md", "*.md\ndocs/**/*.md", "true"),
            ("docs/b.md", "*.md\ndocs/**/*.md", "true"),
            ("notes.txt", "**/*.md\n\n  notes.txt  \n", "true"),
            ("guide/a/b.rst", "guide/**", "true"),
            ("guide/a/b.rst", "guide/*", "false"),
            ("a.mdx", "**/*.md", "false"),
            ("aXmd", "*.md", "false"),
            ("LOUD.MD", "**/*.md", "false"),
            ("docs/tool.py", "**/*.md", "false"),
            ("a.md", "", "false"),
        ]
        for path, patterns, expected in cases:
            with self.subTest(path=path, patterns=patterns):
                self.setUp()
                self.assertEqual(self.detect({path: "x\n"}, patterns=patterns), expected)

    def test_negated_patterns_are_rejected_rather_than_ignored(self):
        self.assertIsNone(self.detect({"a.md": "x\n"}, patterns="**/*.md\n!content/**"))
        self.assertNotEqual(self.repo.result.returncode, 0)

    def test_deletions_and_large_changes_count(self):
        self.assertEqual(self.detect({"app.py": None, "README.md": "new\n"}), "false")
        self.setUp()
        self.assertEqual(self.detect({"README.md": None}), "true")
        self.setUp()
        many = {f"docs/{number:04}.md": "x\n" for number in range(3500)}
        self.assertEqual(self.detect({**many, "zz/last.py": "x\n"}), "false")

    def test_a_pull_request_that_changes_nothing_runs_ci(self):
        self.assertEqual(self.detect({}), "false")

    def test_files_named_like_revisions_do_not_break_detection(self):
        self.assertEqual(self.detect({"HEAD": "x\n", "HEAD^1": "x\n"}), "false")
        self.assertEqual(self.repo.result.returncode, 0, self.repo.result.stderr)

    def test_the_change_is_measured_against_the_base_branch_as_it_is_now(self):
        self.repo.git("checkout", "--quiet", "-b", "topic")
        head = self.repo.commit({"README.md": "new\n"})
        self.repo.git("checkout", "--quiet", "main")
        base = self.repo.commit({"app.py": "print('moved on')\n"})
        self.repo.git("checkout", "--quiet", "--detach")
        self.repo.git("merge", "--quiet", "--no-ff", "-m", "merge", "topic")
        event = {"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}
        self.assertEqual(self.repo.detect("pull_request", event), "true")

    def test_the_shallow_checkout_the_workflow_makes_is_enough(self):
        event = self.repo.pull_request({"README.md": "one\n"}, {"README.md": "two\n"})
        self.repo.git("branch", "--quiet", "merge-ref")
        clone = self.repo.scratch / "clone"
        subprocess.run(
            ["git", "clone", "--quiet", "--depth=2", "--branch=merge-ref",
             self.repo.root.as_uri(), str(clone)],
            check=True,
        )
        self.assertEqual(self.repo.detect("pull_request", event, checkout=clone), "true")

    def test_a_checkout_that_is_not_the_merge_of_the_pull_request_head_reports_nothing(self):
        # Documentation only, so nothing but the guard can stop a positive report.
        event = self.repo.pull_request({"README.md": "one\n"}, {"README.md": "two\n"})
        head = event["pull_request"]["head"]["sha"]
        merge = self.repo.git("rev-parse", "HEAD")
        for label, commit, expected_head in (
            ("the head itself, not a merge", head, head),
            ("a merge of another head", None, "0" * 40),
        ):
            with self.subTest(label):
                self.repo.git("checkout", "--quiet", "--detach", merge if commit is None else commit)
                event["pull_request"]["head"]["sha"] = expected_head
                self.assertNotEqual(self.repo.detect("pull_request", event), "true")

    def test_events_without_a_reliable_range_run_ci(self):
        event = self.repo.pull_request({"README.md": "new\n"})
        for event_name in ("workflow_dispatch", "schedule", "merge_group", "pull_request_target"):
            with self.subTest(event_name=event_name):
                self.assertEqual(self.repo.detect(event_name, event), "false")


class RunOnlyPatternTests(unittest.TestCase):
    PATTERNS = "tools/**\nMakefile"

    def setUp(self):
        self.repo = Repository(self)
        self.repo.commit({"README.md": "readme\n", "app.py": "print(1)\n"})

    def matched(self, *commits, patterns=PATTERNS):
        event = self.repo.pull_request(*commits)
        return self.repo.detect(
            "pull_request", event, run_only=patterns, output_name="run-only-matched"
        )

    def test_a_pull_request_that_touches_none_of_the_paths_is_not_matched(self):
        self.assertEqual(self.matched({"app.py": "print(2)\n", "lib/Makefile": "x\n"}), "false")

    def test_one_matching_file_among_others_is_a_match(self):
        for path in ("tools/deep/run.py", "Makefile"):
            with self.subTest(path=path):
                self.setUp()
                self.assertEqual(self.matched({"app.py": "2\n"}, {path: "x\n"}), "true")

    def test_a_change_under_github_always_matches(self):
        for path in (".github/workflows/ci.yml", "sub/.github/a"):
            with self.subTest(path=path):
                self.setUp()
                self.assertEqual(self.matched({path: "x\n"}), "true")

    def test_leaving_the_patterns_blank_matches_everything(self):
        for patterns in ("", "\n  \n"):
            with self.subTest(patterns=patterns):
                self.setUp()
                self.assertEqual(self.matched({"app.py": "2\n"}, patterns=patterns), "true")

    def test_a_change_that_cannot_be_determined_is_a_match(self):
        self.assertEqual(self.matched({}), "true")
        self.setUp()
        event = self.repo.pull_request({"app.py": "2\n"})
        event["pull_request"]["head"]["sha"] = "0" * 40
        self.assertEqual(
            self.repo.detect("pull_request", event, run_only="tools/**",
                             output_name="run-only-matched"),
            "true",
        )

    def test_only_pull_requests_are_filtered(self):
        before = self.repo.git("rev-parse", "HEAD")
        self.repo.commit({"app.py": "2\n"})
        push = {"before": before, "created": False, "deleted": False, "forced": False,
                "repository": {"default_branch": "main"}}
        for event_name in ("push", "schedule", "workflow_dispatch"):
            with self.subTest(event_name=event_name):
                self.assertEqual(
                    self.repo.detect(event_name, push, run_only="tools/**",
                                     output_name="run-only-matched"),
                    "true",
                )

    def test_negated_patterns_fail_the_detector_and_name_the_input(self):
        self.assertIsNone(self.matched({"app.py": "2\n"}, patterns="**\n!docs/**"))
        self.assertNotEqual(self.repo.result.returncode, 0)
        self.assertIn("run-only-patterns does not support negation", self.repo.result.stderr)

    def test_the_two_reports_are_independent(self):
        event = self.repo.pull_request({"tools/README.md": "x\n"})
        for output_name in ("docs-only", "run-only-matched"):
            with self.subTest(output_name=output_name):
                self.assertEqual(
                    self.repo.detect("pull_request", event, run_only="tools/**",
                                     output_name=output_name),
                    "true",
                )


class PushTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repository(self)
        self.before = self.repo.commit({"README.md": "readme\n", "app.py": "print(1)\n"})

    def push(self, before=None, ref="refs/heads/main", **flags):
        event = {
            "before": before or self.before,
            "after": self.repo.git("rev-parse", "HEAD"),
            "created": False, "deleted": False, "forced": False,
            "repository": {"default_branch": "main"},
            **flags,
        }
        return self.repo.detect("push", event, ref=ref)

    def test_a_documentation_push_to_the_default_branch_is_documentation_only(self):
        self.repo.commit({"README.md": "one\n"})
        self.repo.commit({"docs/two.md": "two\n"})
        self.assertEqual(self.push(), "true")

    def test_every_pushed_commit_counts(self):
        self.repo.commit({"app.py": "print(2)\n"})
        self.repo.commit({"README.md": "new\n"})
        self.assertEqual(self.push(), "false")

    def test_pushes_without_a_reliable_range_run_ci(self):
        self.repo.commit({"README.md": "new\n"})
        for label, options in (
            ("all-zero base", {"before": "0" * 40}),
            ("new ref", {"created": True}),
            ("deleted ref", {"deleted": True}),
            ("force push", {"forced": True}),
            ("another branch", {"ref": "refs/heads/release"}),
            ("tag", {"ref": "refs/tags/v1.0.0"}),
        ):
            with self.subTest(label):
                self.assertEqual(self.push(**options), "false")

    def test_a_base_that_is_missing_or_not_an_ancestor_runs_ci(self):
        self.repo.commit({"README.md": "new\n"})
        self.repo.git("checkout", "--quiet", "-b", "other", self.before)
        unrelated = self.repo.commit({"docs/other.md": "x\n"})
        self.repo.git("checkout", "--quiet", "main")
        for label, before in (("missing", "1" * 40), ("not an ancestor", unrelated)):
            with self.subTest(label):
                self.assertEqual(self.push(before=before), "false")
                # A failed job would turn the whole `ci` call red and block its dependents.
                self.assertEqual(self.repo.result.returncode, 0, self.repo.result.stderr)


if __name__ == "__main__":
    unittest.main()
