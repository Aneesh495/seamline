"""Replay the exact native compiler evidence, not merely a self-reported digest."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze import canonical


def cli(*args):
    return subprocess.run([sys.executable, "scripts/analyze.py", *args], cwd=ROOT,
                          env=os.environ, capture_output=True, text=True, timeout=90)


def reseal(report):
    receipt = report["receipt"]
    receipt.pop("reportSHA256", None)
    receipt["reportSHA256"] = hashlib.sha256(canonical(report).encode()).hexdigest()


class ReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = cli("--contract", "webhook", "--policy", "examples/policy-strict.json")
        if result.returncode != 3:
            raise RuntimeError(result.stderr)
        cls.report = json.loads(result.stdout)

    def verify(self, report, *args):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "receipt.json"
            path.write_text(report if isinstance(report, str) else canonical(report))
            return cli("--verify-report", str(path), *args)

    def test_real_denial_receipt_replays_with_policy_status(self):
        self.assertIn("receipt", self.report)
        digest = self.report["receipt"]["reportSHA256"]
        self.assertEqual(self.report["receipt"]["format"], "seamline-report-v1")
        self.assertIn("contracts/webhook.cue", self.report["receipt"]["sourceFiles"])
        self.assertIn("analysis/policy.cue", self.report["receipt"]["sourceFiles"])
        self.assertEqual(self.report["receipt"]["cueVersion"], "cue version v0.18.1")
        result = self.verify(self.report, "--expected-sha256", digest, "--jobs", "1")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "verified": True, "reportSHA256": digest, "comparison": self.report["comparison"],
            "policyPassed": False,
        })

    def test_unhashed_tamper_and_wrong_external_digest_rejected(self):
        changed = copy.deepcopy(self.report)
        changed["counts"]["breaking"] = 0
        self.assertEqual(self.verify(changed).returncode, 2)
        self.assertEqual(self.verify(self.report, "--expected-sha256", "0" * 64).returncode, 2)

    def test_rehashed_false_claims_and_source_fingerprints_rejected(self):
        for mutate in (
            lambda r: r["rows"][0].update(oldOK=not r["rows"][0]["oldOK"]),
            lambda r: r["policy"].update(passed=True),
            lambda r: r["receipt"]["sourceFiles"].update({"contracts/webhook.cue": "0" * 64}),
        ):
            with self.subTest(mutate=mutate):
                changed = copy.deepcopy(self.report)
                mutate(changed)
                reseal(changed)
                result = self.verify(changed)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertEqual(result.stdout, "")

    def test_duplicate_and_nonfinite_json_rejected(self):
        self.assertIn("receipt", self.report)
        for text in ('{"receipt":null,"receipt":{}}', '{"receipt":{"bad":NaN}}'):
            with self.subTest(text=text):
                result = self.verify(text)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_allow_receipt_replays_and_is_independent_of_json_whitespace(self):
        approved = cli("--contract", "webhook", "--policy", "examples/policy-webhook-migration.json")
        self.assertEqual(approved.returncode, 0, approved.stderr)
        document = json.loads(approved.stdout)
        result = self.verify(json.dumps(document, indent=1), "--jobs", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["policyPassed"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO is POSIX-only")
    def test_nonregular_report_fails_before_reading(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "block.json"
            os.mkfifo(path)
            result = subprocess.run([sys.executable, "scripts/analyze.py", "--verify-report", str(path)],
                                    cwd=ROOT, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn("regular file", result.stderr)
