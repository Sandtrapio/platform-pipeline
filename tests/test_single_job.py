"""The opt-in `single-job` input of ci.yml: one billed job instead of up to four."""

from itertools import product
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest

from test_docs_only import detector_script
from test_draft_gate import (
    EVENTS, SHARED_JOBS, block, evaluate, job_runs, jobs, scalars, workflow_lines,
)


def step_blocks(lines):
    """Split the steps of the `check` job into lists of lines, one per step."""
    steps = block(lines, "jobs", "check", "steps")
    found, current = [], None
    for line in steps:
        if line.startswith("      - name:"):
            current = [line]
            found.append(current)
        elif current is not None:
            current.append(line)
    return found


def step_script(step):
    body = step[step.index("        run: |") + 1:]
    body = body[:next((i for i, l in enumerate(body) if l.startswith("      #")), len(body))]
    return textwrap.dedent("\n".join(body)) + "\n"


def run_step(step, env, output_name=None):
    """Run a step's real shell; return what it wrote to GITHUB_OUTPUT."""
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "step.sh"
        script.write_text(step_script(step))
        output = Path(scratch) / "output"
        output.touch()
        subprocess.run(["bash", "-eo", "pipefail", str(script)], check=True,
                       env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(output), **env})
        return output.read_text()


def run_report(report, outcomes):
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "report.sh"
        script.write_text(step_script(report))
        return subprocess.run(["bash", "-e", str(script)], capture_output=True,
                              env={"PATH": os.environ["PATH"], "OUTCOMES": outcomes}).returncode


def run_install(step, env, packaging=True):
    """Run the Python install script with python and pip replaced by loggers."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "bin").mkdir()
        log = root / "calls"
        for tool in ("python", "pip"):
            stub = root / "bin" / tool
            stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n')
            stub.chmod(0o755)
        work = root / "work"
        work.mkdir()
        for name in ("requirements.txt", "requirements-dev.txt") + (("pyproject.toml",) if packaging else ()):
            (work / name).write_text("-r missing.txt\n")
        script = root / "install.sh"
        script.write_text(step_script(step))
        subprocess.run(["bash", "-e", str(script)], check=True, cwd=work,
                       env={"PATH": f"{root / 'bin'}:{os.environ['PATH']}", **env})
        return log.read_text().splitlines() if log.exists() else []


def step_field(step, key):
    return next((m[1] for m in (re.match(rf"        {key}: (.*)$", l) for l in step) if m), None)


class SingleJobTests(unittest.TestCase):
    def setUp(self):
        self.lines = workflow_lines("ci")
        self.jobs = jobs(self.lines)
        self.steps = step_blocks(self.lines)

    def test_it_is_an_optional_boolean_that_defaults_to_off(self):
        declared = scalars(block(self.lines, "on", "workflow_call", "inputs", "single-job"), 4)
        self.assertEqual(
            (declared["type"], declared["required"], declared["default"]),
            ("boolean", "false", "false"),
        )

    def test_the_check_job_runs_only_when_asked_and_not_on_a_draft(self):
        self.assertEqual(self.jobs["check"]["name"], "check")
        for (github, runs), opted_in, run_on_draft in product(EVENTS, (False, True), (False, True)):
            inputs = {"single-job": opted_in, "run-on-draft": run_on_draft}
            with self.subTest(github=github, inputs=inputs):
                self.assertEqual(
                    evaluate(self.jobs["check"]["if"], {"inputs": inputs, "github": github}),
                    opted_in and (runs or run_on_draft),
                )

    def test_the_separate_jobs_never_run_beside_it(self):
        for job, enable_input in SHARED_JOBS["ci"].items():
            for (github, _), docs_only in product(EVENTS, (False, True)):
                inputs = {"single-job": True, "run-on-draft": True, "skip-docs-only": docs_only,
                          "skip-docs-only-on-push": True, enable_input: True}
                with self.subTest(job=job, github=github, docs_only=docs_only):
                    self.assertFalse(job_runs(self.jobs[job], inputs, github, detector="skipped"))
        for (github, _), docs_only in product(EVENTS, (False, True)):
            inputs = {"single-job": True, "run-on-draft": True, "skip-docs-only": docs_only,
                      "skip-docs-only-on-push": True}
            self.assertFalse(evaluate(self.jobs["changes"]["if"], {"inputs": inputs, "github": github}))

    def test_without_it_the_separate_jobs_are_unchanged(self):
        github = EVENTS[3][0]
        for job, enable_input in SHARED_JOBS["ci"].items():
            inputs = {"single-job": False, "run-on-draft": False, "skip-docs-only": False,
                      enable_input: True}
            self.assertTrue(job_runs(self.jobs[job], inputs, github, detector="skipped"), job)

    def test_it_detects_documentation_with_the_same_script_as_the_changes_job(self):
        steps = {step_field(s, "id"): s for s in self.steps if step_field(s, "id")}
        detect = steps["detect"]
        body = detect[detect.index("        run: |") + 1:]
        # A comment about the next step belongs to the next step.
        body = body[:next((i for i, l in enumerate(body) if l.startswith("      #")), len(body))]
        self.assertEqual(textwrap.dedent("\n".join(body)).rstrip(), detector_script().rstrip())
        self.assertEqual(step_field(detect, "continue-on-error"), "true")
        self.assertEqual(step_field(detect, "working-directory"), ".")

    def stage_steps_that_run(self, inputs, skip="false"):
        contexts = {"inputs": inputs, "steps": {"gate": {"outputs": {"skip": skip}}}}
        return {
            step_field(s, "id") for s in self.steps
            if re.match(r"(lint|build|test)-", step_field(s, "id") or "")
            and evaluate(step_field(s, "if"), contexts)
        }

    def test_exactly_the_right_command_runs_for_each_stage(self):
        stages = (("lint", "enable-lint", "lint-command"), ("build", "enable-build", "build-command"),
                  ("test", "enable-unit-test", "test-command"))
        for language, override in product(("go", "node", "python", "generic"), (False, True)):
            for enabled in product((False, True), repeat=3):
                inputs = {"language": language}
                expected = set()
                for (stage, enable, command), on in zip(stages, enabled):
                    inputs[enable] = on
                    inputs[command] = "make it" if override else ""
                    if on:
                        expected.add(f"{stage}-generic" if override or language == "generic"
                                     else f"{stage}-{language}")
                with self.subTest(language=language, override=override, enabled=enabled):
                    self.assertEqual(self.stage_steps_that_run(inputs), expected)
                    self.assertEqual(self.stage_steps_that_run(inputs, skip="true"), set())

    def test_the_gate_skips_only_after_a_successful_positive_detection(self):
        gate = next(s for s in self.steps if step_field(s, "id") == "gate")
        cases = (
            ("success", "true", "true", "true"),
            ("success", "false", "true", "false"),
            ("success", "", "true", "false"),
            ("failure", "true", "true", "false"),   # a failed detector never skips CI
            ("failure", "", "true", "false"),
            ("skipped", "", "true", "false"),        # detection is off
            ("skipped", "", "false", "true"),        # every stage is off
            ("success", "true", "false", "true"),
        )
        for outcome, docs_only, any_stage, skip in cases:
            with self.subTest(outcome=outcome, docs_only=docs_only, any_stage=any_stage):
                output = run_step(gate, {"DETECT_OUTCOME": outcome, "DOCS_ONLY": docs_only,
                                         "ANY_STAGE": any_stage}, "GITHUB_OUTPUT")
                self.assertEqual(output.strip(), f"skip={skip}")

    def test_the_report_fails_the_job_unless_every_outcome_is_success_or_skipped(self):
        report = next(s for s in self.steps if "Report" in s[0])
        names = re.findall(r"^\s+([a-z]+(?:-[a-z]+)?)=\$\{\{", "\n".join(report), re.M)
        self.assertEqual(len(names), 13)
        quiet = " ".join(f"{n}={'success' if n == 'detect' else 'skipped'}" for n in names)
        self.assertEqual(run_report(report, quiet), 0)
        for name in names:
            with self.subTest(failed=name):
                broken = quiet.replace(f"{name}=success", f"{name}=failure").replace(
                    f"{name}=skipped", f"{name}=failure")
                self.assertNotEqual(run_report(report, broken), 0)

    def test_python_installs_only_what_the_enabled_stages_installed_before(self):
        install = next(s for s in self.steps if s[0].endswith("Install Python dependencies and tools"))
        cases = {
            # (lint default, build on, build default, test on): the pip commands expected
            (False, False, False, False): [],
            # A lint override installs nothing, even with a broken requirements file.
            (False, False, False, False, "broken"): [],
            (True, False, False, False): ["-r requirements-dev.txt", "-r requirements.txt", "ruff"],
            (False, True, False, False): ["-r requirements.txt", "-e .[dev]", "-e ."],
            (False, True, True, False): ["-r requirements.txt", "-e .[dev]", "-e .", "build"],
            (False, False, False, True): ["-r requirements-dev.txt", "-r requirements.txt",
                                          "-e .[dev]", "-e .", "pytest"],
        }
        for key, expected in cases.items():
            lint, build, build_default, test = key[:4]
            with self.subTest(case=key):
                calls = run_install(install, {
                    "LINT_DEFAULT": str(lint).lower(), "BUILD": str(build).lower(),
                    "BUILD_DEFAULT": str(build_default).lower(), "TEST": str(test).lower(),
                })
                self.assertEqual(calls, ["python -m pip install --upgrade pip"] * bool(expected)
                                 + [f"pip install {e}" for e in expected if e != "-e ."])
        # Without packaging metadata the default build installs no `build` package.
        calls = run_install(install, {"LINT_DEFAULT": "false", "BUILD": "true",
                                      "BUILD_DEFAULT": "true", "TEST": "false"}, packaging=False)
        self.assertNotIn("pip install build", calls)

    def test_report_fails_the_job_for_every_step_that_may_fail_without_stopping_it(self):
        tolerant = {step_field(s, "id") for s in self.steps if step_field(s, "continue-on-error")}
        tolerant.discard("detect")
        report = next(s for s in self.steps if "Report" in s[0])
        reported = set(re.findall(r"^\s+([a-z]+-[a-z]+)=\$\{\{ steps\.\1\.outcome \}\}$",
                                  "\n".join(report), re.M))
        self.assertEqual(reported, tolerant)
        self.assertEqual(len(tolerant), 12)
        self.assertEqual(step_field(report, "if"), "${{ !cancelled() }}")

    def test_self_validation_calls_the_shared_workflow_with_it(self):
        for job in ("ci", "node-ci"):
            definition = block(workflow_lines("self-validate"), "jobs", job)
            self.assertEqual(scalars(definition, 3).get("single-job"), "true", job)

    def test_self_validation_cancels_superseded_pull_request_runs_only(self):
        text = "\n".join(workflow_lines("self-validate"))
        self.assertIn("group: self-validate-${{ github.event.pull_request.number || github.sha }}", text)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", text)


if __name__ == "__main__":
    unittest.main()
