import json
from pathlib import Path
import subprocess
import tempfile
import unittest


SCAFFOLD = Path(__file__).resolve().parents[1] / "scripts/scaffold"
CALLER = ".github/workflows/pipeline.yml"


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name) / "consumer"
        self.repo.mkdir()
        self.git("init", "--quiet", "--initial-branch=feature")
        self.target = self.repo / CALLER

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def scaffold(self, *args, language="go", status=0):
        result = subprocess.run(
            [str(SCAFFOLD), str(self.repo), "--language", language, *args],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def test_preview_apply_and_repeat_use_origin_default_branch(self):
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        preview = self.scaffold()
        self.assertIn("ci / lint, ci / build, ci / unit-test, security / secrets", preview.stdout)
        self.assertFalse((self.repo / ".github").exists())

        self.scaffold("--apply")
        content = self.target.read_text()
        self.assertIn('branches: ["trunk"]', content)
        self.assertIn("  pull_request:", content)
        self.assertIn("    types: [opened, synchronize, reopened, ready_for_review]", content)
        self.assertIn("permissions: {}", content)
        self.assertIn("enable-dependencies: false", content)
        self.assertIn("enable-iac: false", content)
        for job in ("ci", "security"):
            self.assertIn(
                f"  {job}:\n"
                f"    uses: Sandtrapio/platform-pipeline/.github/workflows/{job}.yml@v1\n"
                "    permissions:\n"
                "      contents: read\n",
                content,
            )
        self.assertTrue(preview.stdout.endswith(content))
        self.assertIn("Already installed", self.scaffold("--apply").stdout)
        self.assertEqual(self.target.read_text(), content)

    def test_node_overrides_and_optional_scans(self):
        (self.repo / "js project").mkdir()
        (self.repo / "infra").mkdir()
        result = self.scaffold(
            "--apply", "--branch", "release/1+hotfix", "--ref", "v1.2.3",
            "--language-version", "24", "--package-manager", "pnpm",
            "--working-directory", "js project", "--dependencies", "--iac-directory", "infra",
            language="node",
        )
        self.assertIn("security / dependencies, security / iac", result.stdout)
        content = self.target.read_text()
        branch = next(line.split(": ", 1)[1] for line in content.splitlines() if "branches:" in line)
        self.assertEqual(json.loads(branch), [r"release/1\+hotfix"])
        self.assertIn('language: "node"', content)
        self.assertIn('node-version: "24"', content)
        self.assertIn('package-manager: "pnpm"', content)
        self.assertEqual(content.count('working-directory: "js project"'), 2)
        self.assertEqual(content.count("@v1.2.3"), 2)
        self.assertIn("enable-dependencies: true", content)
        self.assertIn("enable-iac: true", content)
        self.assertIn('iac-directory: "infra"', content)

    def test_python_version_and_sha_pin(self):
        sha = "a" * 40
        self.scaffold("--apply", "--branch", "main", "--ref", sha,
                      "--language-version", "3.13", language="python")
        content = self.target.read_text()
        self.assertIn('language: "python"', content)
        self.assertIn('python-version: "3.13"', content)
        self.assertEqual(content.count(f"@{sha}"), 2)

    def test_generic_commands_are_required_for_enabled_jobs(self):
        invalid = self.scaffold("--apply", "--branch", "main", language="generic", status=1)
        self.assertIn("requires --lint-command", invalid.stderr)
        self.assertFalse(self.target.exists())

        command = 'printf "%s\\n" "result: #1"'
        result = self.scaffold(
            "--apply", "--branch", "main", "--lint-command", command,
            "--skip", "build", "--test-command", "make test", language="generic",
        )
        content = self.target.read_text()
        self.assertIn('language: "generic"', content)
        self.assertIn(f"lint-command: {json.dumps(command)}", content)
        self.assertIn("enable-build: false", content)
        self.assertIn('test-command: "make test"', content)
        self.assertNotIn("ci / build", result.stdout)

    def test_other_workflow_requires_review_before_apply(self):
        other = self.target.with_name("lint.yaml")
        other.parent.mkdir(parents=True)
        other.write_text("name: lint\n")
        args = ("--branch", "main")
        self.assertIn(".github/workflows/lint.yaml", self.scaffold(*args).stdout)
        self.scaffold(*args, "--apply", status=1)
        self.assertFalse(self.target.exists())
        self.scaffold(*args, "--apply", "--allow-existing-workflows")
        self.assertTrue(self.target.exists())
        self.assertEqual(other.read_text(), "name: lint\n")

    def test_existing_caller_cannot_be_replaced(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text("name: custom pipeline\n")
        result = self.scaffold(
            "--branch", "main", "--apply", "--allow-existing-workflows", status=1
        )
        self.assertIn("Existing .github/workflows/pipeline.yml differs", result.stdout)
        self.assertIn("name: pipeline", result.stdout)
        self.assertEqual(self.target.read_text(), "name: custom pipeline\n")

    def test_invalid_input_leaves_checkout_untouched(self):
        cases = [
            ((), "Pass --branch"),
            (("--branch", "main*"), "Invalid branch"),
            (("--branch", "main", "--ref", "main"), "version tag or a full commit SHA"),
            (("--branch", "main", "--working-directory", ".."), "directory inside the target"),
            (("--branch", "main", "--iac-directory", "missing"), "does not exist"),
            (("--branch", "main", "--package-manager", "npm"), "requires node"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.scaffold(*args, "--apply", status=1)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.repo / ".github").exists())

    def test_symlinked_workflow_directory_is_rejected(self):
        outside = self.repo.parent / "outside"
        outside.mkdir()
        (self.repo / ".github").symlink_to(outside, target_is_directory=True)
        result = self.scaffold("--branch", "main", "--apply", status=1)
        self.assertIn("Expected a regular path at .github", result.stderr)
        self.assertFalse((outside / "workflows").exists())
