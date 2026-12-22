"""The opt-in `single-job` input of ci.yml: one billed job instead of up to four."""

from itertools import product
import re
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
        self.assertEqual(textwrap.dedent("\n".join(body)).rstrip(), detector_script().rstrip())
        self.assertEqual(step_field(detect, "continue-on-error"), "true")
        self.assertEqual(step_field(detect, "working-directory"), ".")

    def test_every_step_after_detection_is_skipped_on_a_documentation_only_report(self):
        for step in self.steps[2:]:
            name = step[0]
            if "Report" in name or "Validate language" in name:
                continue
            with self.subTest(step=name):
                self.assertIn("steps.detect.outputs.docs-only != 'true'", step_field(step, "if"))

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
