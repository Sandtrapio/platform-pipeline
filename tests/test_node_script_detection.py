import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
FIXTURE = ROOT / "tests/fixtures/node"
CHECK = re.compile(r'if node -e "([^"]+)"; then')
SCRIPT_NAME = re.compile(r"scripts.*?(lint|build|test)")


class NodeScriptDetectionTests(unittest.TestCase):
    def workflow_checks(self):
        checks = {}
        for expression in CHECK.findall(WORKFLOW.read_text()):
            match = SCRIPT_NAME.search(expression)
            self.assertIsNotNone(match, expression)
            checks[match.group(1)] = expression
        self.assertEqual(set(checks), {"lint", "build", "test"})
        return checks

    def run_check(self, expression, directory):
        return subprocess.run(
            ["node", "-e", expression], cwd=directory, capture_output=True, text=True,
        )

    def test_consumer_scripts_are_detected(self):
        checks = self.workflow_checks()
        package = json.loads((FIXTURE / "package.json").read_text())
        self.assertEqual(set(package["scripts"]), {"lint", "build", "test"})

        for name, expression in checks.items():
            with self.subTest(script=name):
                result = self.run_check(expression, FIXTURE)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_script_is_not_detected(self):
        checks = self.workflow_checks()
        with tempfile.TemporaryDirectory() as directory:
            package = {"scripts": {"build": "node scripts/run.js build", "test": "node scripts/run.js test"}}
            (Path(directory) / "package.json").write_text(json.dumps(package))
            result = self.run_check(checks["lint"], directory)
            self.assertNotEqual(result.returncode, 0)

    def test_declared_empty_script_is_detected(self):
        checks = self.workflow_checks()
        with tempfile.TemporaryDirectory() as directory:
            package = {"scripts": {"lint": ""}}
            (Path(directory) / "package.json").write_text(json.dumps(package))
            result = self.run_check(checks["lint"], directory)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
