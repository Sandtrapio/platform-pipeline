"""Draft pull request contract of the shared jobs, self-validation and example callers.

Evaluates the `if:` expressions as written in the workflows against event payloads.
The reader and evaluator cover only the YAML and expression syntax these files use,
and fail on anything else.
"""

from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PR_TYPES = {"opened", "synchronize", "reopened", "ready_for_review"}

# Shared workflow -> job id (also the check name) -> the input that disables the job.
SHARED_JOBS = {
    "ci": {"lint": "enable-lint", "build": "enable-build", "unit-test": "enable-unit-test"},
    "security": {
        "secrets": "enable-secrets",
        "dependencies": "enable-dependencies",
        "iac": "enable-iac",
    },
    "build-image": {"build": None},
}


def pull_request(action, draft):
    return {"event_name": "pull_request",
            "event": {"action": action, "pull_request": {"draft": draft}}}


# Event -> whether the jobs run when the caller does not opt in to drafts.
EVENTS = [
    (pull_request("opened", True), False),
    (pull_request("synchronize", True), False),
    (pull_request("reopened", True), False),
    (pull_request("opened", False), True),
    (pull_request("synchronize", False), True),
    (pull_request("reopened", False), True),
    (pull_request("ready_for_review", False), True),
    ({"event_name": "push", "event": {}}, True),
    ({"event_name": "workflow_dispatch", "event": {}}, True),
]

TOKEN = re.compile(r"\s*(&&|\|\||!=|==|!|\(|\)|'[^']*'|[A-Za-z_][A-Za-z0-9_.-]*)")


def evaluate(expression, contexts):
    """Evaluate a GitHub Actions expression; a missing property is null (None)."""
    text = expression.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    tokens, position = [], 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            raise ValueError(f"Unsupported syntax in expression: {expression}")
        tokens.append(match[1])
        position = match.end()

    def take(*expected):
        if tokens and tokens[0] in expected:
            return tokens.pop(0)
        return None

    def number(value):
        if isinstance(value, str):
            return 0 if value == "" else float("nan")  # only '' compares with null here
        return 0 if value is None else int(value)

    def equals(left, right):
        if isinstance(left, str) and isinstance(right, str):
            return left.lower() == right.lower()
        # GitHub coerces to numbers when the types differ.
        return number(left) == number(right)

    def operand():
        if take("!"):
            return not operand()
        if take("("):
            value = either()
            if not take(")"):
                raise ValueError(f"Unbalanced parentheses: {expression}")
            return value
        if tokens and tokens[0].startswith("'"):
            return tokens.pop(0)[1:-1]
        if take("cancelled"):
            if not (take("(") and take(")")):
                raise ValueError(f"Expected cancelled(): {expression}")
            return contexts["cancelled"]
        if not tokens or not (tokens[0][0].isalpha() or tokens[0][0] == "_"):
            raise ValueError(f"Expected an operand: {expression}")
        name = tokens.pop(0)
        if name in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[name]
        root, *path = name.split(".")
        value = contexts[root]
        for part in path:
            value = None if value is None else value.get(part)
        return value

    def comparison():
        value = operand()
        while operator := take("==", "!="):
            equal = equals(value, operand())
            value = equal if operator == "==" else not equal
        return value

    def both():
        value = comparison()
        while take("&&"):
            right = comparison()
            value = right if value else value
        return value

    def either():
        value = both()
        while take("||"):
            right = both()
            value = value if value else right
        return value

    result = either()
    if tokens:
        raise ValueError(f"Unsupported syntax in expression: {expression}")
    return bool(result)


def job_runs(job, inputs, github, detector="success", docs_only="", cancelled=False,
             run_only_matched=""):
    """Whether a job starts, given the result and output of the job it needs."""
    condition = job["if"]
    outputs = {"docs-only": docs_only, "run-only-matched": run_only_matched}
    needs = {"changes": {"result": detector, "outputs": outputs}}
    # Without a status function GitHub also requires success() of everything needed.
    if "needs" in job and "cancelled()" not in condition and detector != "success":
        return False
    return evaluate(condition, {
        "inputs": inputs, "github": github, "needs": needs, "cancelled": cancelled,
    })


def block(lines, *keys):
    """Return the lines nested under a key path of a two-space indented YAML file."""
    for depth, key in enumerate(keys):
        header = f"{'  ' * depth}{key}:"
        if header not in lines:
            raise ValueError(f"Missing key: {'.'.join(keys)}")
        rest = lines[lines.index(header) + 1:]
        indent = "  " * (depth + 1)
        end = next(
            (i for i, line in enumerate(rest)
             if line.strip() and not line.startswith(indent) and not line.lstrip().startswith("#")),
            len(rest),
        )
        lines = rest[:end]
    return lines


def scalars(lines, depth):
    """Return the `key: value` pairs at one nesting depth; nested blocks map to ''."""
    pattern = re.compile(rf"{'  ' * depth}([^\s#][^:]*):(?: +(.*))?$")
    return {m[1]: (m[2] or "") for m in map(pattern.match, lines) if m}


def workflow_lines(name):
    return (ROOT / ".github/workflows" / f"{name}.yml").read_text().splitlines()


def jobs(lines):
    section = block(lines, "jobs")
    return {job: scalars(block(lines, "jobs", job), 2) for job in scalars(section, 1)}


def pull_request_types(lines):
    """Return the activity types listed on the pull_request trigger, or an empty set."""
    types = scalars(block(lines, "on", "pull_request"), 2).get("types", "")
    return set(re.findall(r"[a-z_]+", types))


class SharedWorkflowTests(unittest.TestCase):
    def test_every_job_skips_drafts_unless_the_caller_opts_in(self):
        for workflow, expected_jobs in SHARED_JOBS.items():
            found = jobs(workflow_lines(workflow))
            detector = {"changes"} if workflow == "ci" else set()
            self.assertEqual(set(found), set(expected_jobs) | detector, workflow)
            for job, enable_input in expected_jobs.items():
                self.assertEqual(found[job].get("name"), job)
                self.assertIn("if", found[job], f"{workflow} / {job} is not gated")
                enabled_values = (True, False) if enable_input else (True,)
                for (github, runs), opt_in, enabled in product(EVENTS, (False, True), enabled_values):
                    inputs = {"run-on-draft": opt_in, "skip-docs-only": False}
                    if enable_input:
                        inputs[enable_input] = enabled
                    with self.subTest(job=f"{workflow} / {job}", github=github, inputs=inputs):
                        self.assertEqual(
                            job_runs(found[job], inputs, github, detector="skipped"),
                            enabled and (runs or opt_in),
                        )

    def test_draft_opt_in_is_an_optional_boolean_that_defaults_to_off(self):
        for workflow in SHARED_JOBS:
            with self.subTest(workflow=workflow):
                declared = scalars(
                    block(workflow_lines(workflow), "on", "workflow_call", "inputs", "run-on-draft"), 4
                )
                self.assertEqual(declared["type"], "boolean")
                self.assertEqual(declared["required"], "false")
                self.assertEqual(declared["default"], "false")


class DocumentationOnlyGateTests(unittest.TestCase):
    def setUp(self):
        self.jobs = jobs(workflow_lines("ci"))
        self.ready = pull_request("synchronize", False)

    def test_application_jobs_skip_only_on_a_positive_documentation_only_report(self):
        for job, enable_input in SHARED_JOBS["ci"].items():
            self.assertEqual(self.jobs[job]["needs"], "changes")
            inputs = {"run-on-draft": False, "skip-docs-only": True, enable_input: True}
            for detector, docs_only, runs in (
                ("success", "true", False),
                ("success", "false", True),
                ("success", "", True),
                ("failure", "", True),
                # A job can fail after its output is written, for example in a post step.
                ("failure", "true", True),
                ("cancelled", "", True),
                ("cancelled", "true", True),
                ("skipped", "", True),
            ):
                with self.subTest(job=job, detector=detector, docs_only=docs_only):
                    self.assertEqual(
                        job_runs(self.jobs[job], inputs, self.ready, detector, docs_only), runs
                    )
            with self.subTest(job=job, case="cancelled run"):
                self.assertFalse(
                    job_runs(self.jobs[job], inputs, self.ready, "cancelled", cancelled=True)
                )

    def test_a_disabled_job_stays_off_whatever_the_detector_says(self):
        for job, enable_input in SHARED_JOBS["ci"].items():
            inputs = {"run-on-draft": False, "skip-docs-only": True, enable_input: False}
            for detector, docs_only in (("success", "false"), ("failure", "")):
                with self.subTest(job=job, detector=detector):
                    self.assertFalse(
                        job_runs(self.jobs[job], inputs, self.ready, detector, docs_only)
                    )

    def test_a_draft_uses_no_runner_at_all(self):
        inputs = {"run-on-draft": False, "skip-docs-only": True,
                  **{name: True for name in SHARED_JOBS["ci"].values()}}
        draft = pull_request("synchronize", True)
        self.assertFalse(evaluate(self.jobs["changes"]["if"], {"inputs": inputs, "github": draft}))
        for job in SHARED_JOBS["ci"]:
            with self.subTest(job=job):
                self.assertFalse(job_runs(self.jobs[job], inputs, draft, detector="skipped"))

    def test_the_detector_runs_only_for_callers_that_opt_in(self):
        self.assertEqual(self.jobs["changes"]["name"], "changes")
        for (github, runs), opted_in, on_push, run_on_draft in product(
            EVENTS, (False, True), (False, True), (False, True)
        ):
            inputs = {"skip-docs-only": opted_in, "skip-docs-only-on-push": on_push,
                      "run-on-draft": run_on_draft}
            event = github["event_name"]
            compared = event == "pull_request" or (event == "push" and on_push)
            with self.subTest(github=github, inputs=inputs):
                self.assertEqual(
                    evaluate(self.jobs["changes"]["if"], {"inputs": inputs, "github": github}),
                    opted_in and compared and (runs or run_on_draft),
                )

    def test_documentation_skipping_is_opt_in_with_a_markdown_default(self):
        for name, kind, default in (
            ("skip-docs-only", "boolean", "false"),
            ("skip-docs-only-on-push", "boolean", "false"),
            ("docs-patterns", "string", '"**/*.md"'),
        ):
            declared = scalars(
                block(workflow_lines("ci"), "on", "workflow_call", "inputs", name), 4
            )
            self.assertEqual(
                (declared["type"], declared["required"], declared["default"]),
                (kind, "false", default),
            )

    def test_the_security_workflow_does_not_skip_documentation_changes(self):
        security = "\n".join(workflow_lines("security"))
        self.assertNotIn("docs-only", security)
        self.assertNotIn("needs:", security)


class RunOnlyGateTests(unittest.TestCase):
    def setUp(self):
        self.jobs = jobs(workflow_lines("ci"))
        self.ready = pull_request("synchronize", False)

    def inputs(self, skip_docs_only=False, **more):
        return {"run-on-draft": False, "skip-docs-only": skip_docs_only,
                "skip-docs-only-on-push": False, "run-only-patterns": "tools/**",
                **{name: True for name in SHARED_JOBS["ci"].values()}, **more}

    def test_application_jobs_skip_only_on_a_positive_report_of_no_match(self):
        for job in SHARED_JOBS["ci"]:
            for detector, matched, runs in (
                ("success", "false", False),
                ("success", "true", True),
                ("success", "", True),
                ("failure", "false", True),
                ("cancelled", "false", True),
                ("skipped", "", True),
            ):
                with self.subTest(job=job, detector=detector, matched=matched):
                    self.assertEqual(
                        job_runs(self.jobs[job], self.inputs(), self.ready, detector,
                                 run_only_matched=matched),
                        runs,
                    )

    def test_either_filter_can_skip_the_jobs(self):
        for job in SHARED_JOBS["ci"]:
            for skip_docs_only, docs_only, matched, runs in (
                (True, "true", "true", False),
                (True, "false", "true", True),
                (True, "false", "false", False),
                # The detector also runs for run-only-patterns alone: documentation still counts.
                (False, "true", "true", True),
            ):
                with self.subTest(job=job, skip=skip_docs_only, docs=docs_only, matched=matched):
                    self.assertEqual(
                        job_runs(self.jobs[job], self.inputs(skip_docs_only), self.ready,
                                 docs_only=docs_only, run_only_matched=matched),
                        runs,
                    )

    def test_the_detector_runs_on_pull_requests_when_patterns_are_given(self):
        for (github, runs), skip_docs_only in product(EVENTS, (False, True)):
            inputs = self.inputs(skip_docs_only)
            with self.subTest(github=github, skip_docs_only=skip_docs_only):
                self.assertEqual(
                    evaluate(self.jobs["changes"]["if"], {"inputs": inputs, "github": github}),
                    runs and github["event_name"] == "pull_request",
                )

    def test_the_patterns_are_optional_and_reach_the_detector(self):
        declared = scalars(
            block(workflow_lines("ci"), "on", "workflow_call", "inputs", "run-only-patterns"), 4
        )
        self.assertEqual(
            (declared["type"], declared["required"], declared["default"]),
            ("string", "false", '""'),
        )
        detector = "\n".join(block(workflow_lines("ci"), "jobs", "changes"))
        self.assertIn("RUN_ONLY_PATTERNS: ${{ inputs.run-only-patterns }}", detector)
        self.assertIn("run-only-matched: ${{ steps.detect.outputs.run-only-matched }}", detector)


class SelfValidationTests(unittest.TestCase):
    def test_every_job_skips_drafts_and_runs_otherwise(self):
        found = jobs(workflow_lines("self-validate"))
        delegated = {"ci": "ci.yml", "node-ci": "ci.yml", "security": "security.yml"}
        self.assertEqual(set(found), {"lint-workflows"} | set(delegated))
        self.assertIn("if", found["lint-workflows"], "lint-workflows is not gated")
        for github, runs in EVENTS:
            with self.subTest(github=github):
                self.assertEqual(
                    evaluate(found["lint-workflows"]["if"], {"github": github}), runs
                )
        # The other jobs delegate to the gated workflows and must not opt in.
        for job, workflow in delegated.items():
            self.assertEqual(found[job]["uses"], f"./.github/workflows/{workflow}")
            self.assertNotIn("if", found[job])
            definition = block(workflow_lines("self-validate"), "jobs", job)
            self.assertNotIn("run-on-draft", "\n".join(definition))

    def test_the_documentation_only_detector_is_exercised(self):
        definition = block(workflow_lines("self-validate"), "jobs", "ci")
        self.assertEqual(scalars(definition, 3).get("skip-docs-only"), "true")

    def test_marking_a_pull_request_ready_starts_a_run(self):
        self.assertEqual(pull_request_types(workflow_lines("self-validate")), PR_TYPES)


class ExampleCallerTests(unittest.TestCase):
    def test_every_pull_request_trigger_includes_ready_for_review(self):
        examples = {
            path.name: path.read_text() for path in (ROOT / "examples/callers").glob("*.yml")
        }
        guide = (ROOT / "docs/CONSUMER_GUIDE.md").read_text()
        for number, snippet in enumerate(re.findall(r"^```yaml\n(.*?)^```", guide, re.M | re.S)):
            examples[f"guide snippet {number}"] = snippet
        triggered = {
            name: text.splitlines() for name, text in examples.items()
            if re.search(r"^  pull_request:", text, re.M)
        }
        self.assertEqual(
            set(triggered),
            {"ci.yml", "security.yml", "pipeline.infrabuilder.yml",
             "guide snippet 0", "guide snippet 2"},
        )
        for name, lines in triggered.items():
            with self.subTest(caller=name):
                self.assertEqual(pull_request_types(lines), PR_TYPES)


if __name__ == "__main__":
    unittest.main()
