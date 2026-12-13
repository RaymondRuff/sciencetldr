"""Runs the Cloudflare clock's own tests (node:test), so one command tests both.

The Worker is JavaScript with no dependencies at run time; its tests need only
node, version 22 or later. Skipped, and said so, where node is missing.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

CLOCK_DIR = Path(__file__).resolve().parent.parent / "cloudflare" / "clock"


class ClockWorkerTests(unittest.TestCase):
    def test_the_workers_node_tests_pass(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed; run `npm test` in cloudflare/clock")
        major = int(subprocess.run([node, "--version"], capture_output=True, text=True)
                    .stdout.strip().lstrip("v").split(".")[0])
        if major < 22:
            self.skipTest(f"node {major} is too old for the clock's tests; 22 or later")
        files = sorted(str(p.relative_to(CLOCK_DIR)) for p in (CLOCK_DIR / "test").glob("*.test.js"))
        self.assertTrue(files, "the clock has no tests")
        result = subprocess.run(
            [node, "--test", *files], cwd=CLOCK_DIR, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
