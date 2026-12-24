"""Policy gates must fail closed and distinguish rejected compatibility from tool errors."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze import analyze, evaluate_policy, load_policy


class PolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = analyze(4, "webhook")

    def test_budget_and_field_rules_independently(self):
        budget = {"maxBreaking": 22, "minRetained": 10, "prohibitedFields": []}
        good = evaluate_policy(self.report, budget)
        self.assertTrue(good["passed"])
        self.assertEqual(good["observed"], {"breaking": 22, "retained": 10})
        for key, badval, code in (("maxBreaking", 21, "breaking-budget"),
                                    ("minRetained", 11, "retained-floor"),
                                    ("prohibitedFields", ["scheme"], "prohibited-fields")):
            with self.subTest(key=key):
                result = evaluate_policy(self.report, dict(budget, **{key: badval}))
                self.assertFalse(result["passed"])
                self.assertIn(code, result["violations"])
                if key == "prohibitedFields":
                    expected = sorted(row["id"] for row in self.report["rows"]
                                      if row["state"] == "breaking" and
                                      any(r["field"] == "scheme" for r in row["newRejections"]))
                    self.assertEqual(sorted(result["prohibitedWitnesses"]), expected)
                    self.assertGreater(len(expected), 0)

    def test_invalid_policy_is_not_a_compatibility_decision(self):
        base = {"maxBreaking": 0, "minRetained": 1, "prohibitedFields": []}
        for malformed in (dict(base, maxBreaking=-1), dict(base, minRetained=True),
                          dict(base, prohibitedFields=["scheme", "scheme"]),
                          dict(base, prohibitedFields=["schem"]),
                          dict(base, misspelledBudget=100), {"maxBreaking": 0}):
            with self.subTest(malformed=malformed), self.assertRaises(RuntimeError):
                evaluate_policy(self.report, malformed)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "duplicate.json"
            path.write_text('{"maxBreaking":0,"maxBreaking":999}')
            with self.assertRaises(ValueError):
                load_policy(path)

    def test_cli_reports_denial_as_exit_three_with_valid_json(self):
        def cli(*args):
            return subprocess.run([sys.executable, "scripts/analyze.py", "--contract", "webhook", *args],
                                  cwd=ROOT, env=os.environ, capture_output=True, text=True, timeout=90)
        deny = cli("--policy", "examples/policy-strict.json")
        self.assertEqual(deny.returncode, 3, deny.stderr)
        self.assertFalse(json.loads(deny.stdout)["policy"]["passed"])
        allow = cli("--policy", "examples/policy-webhook-migration.json")
        self.assertEqual(allow.returncode, 0, allow.stderr)
        self.assertTrue(json.loads(allow.stdout)["policy"]["passed"])
        missing = cli("--policy", "not-a-file.json")
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(missing.stdout, "")
