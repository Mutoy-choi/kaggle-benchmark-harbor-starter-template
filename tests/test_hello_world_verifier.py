"""Run with python3 -m unittest discover -s tests -v (requires uv)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TASK = Path(__file__).resolve().parents[1] / "tasks" / "hello-world"


class VerifierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = subprocess.check_output(["uv", "cache", "dir"], text=True).strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logs = self.root / "logs" / "verifier"
        self.logs.mkdir(parents=True)
        tests = self.root / "tests"
        shutil.copytree(TASK / "tests", tests)

        # Run the actual verifier with container paths relocated to a temporary
        # directory. Stub only the system package and uv installation steps.
        self.script = (tests / "test.sh").read_text()
        for path in ("/logs/verifier", "/tests/"):
            self.script = self.script.replace(path, "." + path)
        self.outputs = tests / "test_outputs.py"
        self.outputs.write_text(self.outputs.read_text().replace("/app/", "./"))
        self.bin = self.root / ".local" / "bin"
        self.bin.mkdir(parents=True)
        (self.bin / "env").touch()
        for name in ("apt-get", "curl"):
            (self.bin / name).symlink_to("/bin/true")

    def verify(self, expected, **overrides):
        # A retry must not reuse a stale score in either format.
        (self.logs / "reward.json").write_text('{"reward": 1}')
        reward = self.logs / "reward.txt"
        reward.write_text("42\n")
        env = dict(os.environ, HOME=str(self.root), UV_CACHE_DIR=self.cache)
        env["PATH"] = f"{self.bin}:{env['PATH']}"
        result = subprocess.run(
            ["bash", "-c", self.script],
            cwd=self.root,
            env={**env, **overrides},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=90,
            check=False,
        )
        self.assertFalse((self.logs / "reward.json").exists(), result.stdout)
        if expected is None:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(reward.exists(), result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(reward.read_text(), f"{expected}\n")
            report = json.loads((self.logs / "ctrf.json").read_text())
            summary = report["results"]["summary"]
            self.assertEqual(summary["tests"], 2)
            self.assertEqual(summary["failed"] == 0, bool(expected))
        return result

    def test_correct_output(self):
        (self.root / "hello.txt").write_text("Hello, world!\n")
        self.verify(1)

    def test_incorrect_output_even_with_filter(self):
        (self.root / "hello.txt").write_text("Hello!\n")
        self.verify(0, PYTEST_ADDOPTS="-k exists")

    def test_missing_output(self):
        self.verify(0)

    def test_failed_installer_pipeline(self):
        curl = self.bin / "curl"
        curl.unlink()
        curl.write_text("#!/bin/sh\nexit 22\n")
        curl.chmod(0o755)
        self.assertEqual(self.verify(None).returncode, 22)

    def test_unresolved_dependencies(self):
        result = self.verify(
            None, UV_OFFLINE="1", UV_CACHE_DIR=str(self.root / "empty")
        )
        self.assertIn("cache", result.stdout.lower())
        self.assertFalse((self.logs / "ctrf.json").exists())

    def test_collection_error(self):
        self.outputs.write_text("raise RuntimeError('collection failed')\n")
        self.assertIn("collection failed", self.verify(None).stdout)

    def test_no_tests(self):
        self.outputs.write_text("")
        self.assertIn("exit 5", self.verify(None).stdout)

    def test_fixture_error(self):
        self.outputs.write_text("def test_output(missing_fixture): pass\n")
        self.assertIn("setup: failed", self.verify(None).stdout)

    def test_teardown_error_after_failed_assertion(self):
        self.outputs.write_text(
            "def test_output(): assert False\n"
            "def teardown_function(): raise RuntimeError('cleanup failed')\n"
        )
        self.assertIn("teardown: failed", self.verify(None).stdout)
