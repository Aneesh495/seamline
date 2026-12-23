"""The documented make demo entry point must emit just one JSON document."""
import json
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

class CliTests(unittest.TestCase):
    def test_make_demo_machine_readable(self):
        result = subprocess.run(["make", "demo"], cwd=ROOT, env=os.environ,
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["scope"], "declared-finite-witness-corpus")
        self.assertEqual(report["counts"]["total"], 384)
        self.assertEqual(report["verdict"], "breaking-witness-found")

if __name__ == "__main__":
    unittest.main()
