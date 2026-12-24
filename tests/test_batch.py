"""Batch decisions preserve each evidence set and distinguish denial from no policy."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/seamline"


def invoke(*args, cwd=ROOT):
    return subprocess.run([str(CLI), *args], cwd=cwd, env=os.environ,
                          capture_output=True, text=True, timeout=150)


def rehash(report):
    digest = report["receipt"]
    digest.pop("batchSHA256")
    digest["batchSHA256"] = hashlib.sha256(json.dumps(
        report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((ROOT / "examples/batch-webhook.json").read_text())

    def run_manifest(self, manifest, *args):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "manifest.json"
            path.write_text(json.dumps(manifest) if not isinstance(manifest, str) else manifest)
            return invoke("compare-batch", path.name, *args, cwd=folder)

    def replay(self, report, *args):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            path.write_text(json.dumps(report))
            return invoke("verify", "batch", path.name, *args, cwd=folder)

    def test_native_allow_deny_and_replay(self):
        outcome = self.run_manifest(self.manifest, "--jobs", "4")
        self.assertEqual(outcome.returncode, 3, outcome.stderr)
        report = json.loads(outcome.stdout)
        self.assertEqual(report["decision"], "denied")
        self.assertEqual(report["counts"], {"allowed": 1, "denied": 1, "unassessed": 0})
        self.assertEqual([record["name"] for record in report["results"]], ["approved", "strict"])
        for record in report["results"]:
            self.assertIn("reportSHA256", record["report"]["receipt"])
        digest = report["receipt"]["batchSHA256"]
        replay = self.replay(report, "--jobs", "1", "--expected-sha256", digest)
        self.assertEqual(replay.returncode, 3, replay.stderr)
        self.assertEqual(json.loads(replay.stdout), {
            "verified": True, "batchSHA256": digest, "decision": "denied", "counts": report["counts"]})
        self.assertEqual(self.replay(report, "--expected-sha256", "0" * 64).returncode, 2)
        tampered = copy.deepcopy(report)
        tampered["decision"] = "allowed"
        rehash(tampered)
        self.assertEqual(self.replay(tampered).returncode, 2)
        mismatched = copy.deepcopy(report)
        mismatched["receipt"]["evaluatorSHA256"] = "0" * 64
        rehash(mismatched)
        self.assertEqual(self.replay(mismatched).returncode, 2)
        tampered = copy.deepcopy(report)
        tampered["results"][0]["report"]["counts"]["breaking"] = 0
        rehash(tampered)
        self.assertEqual(self.replay(tampered).returncode, 2)

    def test_all_explicit_policies_allow(self):
        result = self.run_manifest({"format": "seamline-batch-v1",
                                    "comparisons": [self.manifest["comparisons"][0]]})
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["decision"], "allowed")
        self.assertIs(report["policyPassed"], True)
        self.assertEqual(report["counts"], {"allowed": 1, "denied": 0, "unassessed": 0})

    def test_no_policy_is_unassessed_not_approval(self):
        item = dict(self.manifest["comparisons"][0])
        item.pop("policy")
        # A missing policy is not implicit acceptance, even alongside an
        # explicitly allowed comparison from a separate registered contract.
        item.update(name="collector-observation", contract="collector")
        result = self.run_manifest({"format": "seamline-batch-v1",
                                    "comparisons": [item, self.manifest["comparisons"][0]]})
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["decision"], "unassessed")
        self.assertIsNone(report["policyPassed"])
        self.assertEqual(report["counts"], {"allowed": 1, "denied": 0, "unassessed": 1})
        self.assertEqual([r["report"]["comparison"]["contract"] for r in report["results"]],
                         ["collector", "webhook"])
        self.assertEqual([r["report"]["counts"]["total"] for r in report["results"]], [384, 128])

    def test_invalid_manifest_fails_without_partial_output(self):
        item = self.manifest["comparisons"][0]
        bad = [
            {"format": "seamline-batch-v1", "comparisons": []},
            {"format": "seamline-batch-v1", "comparisons": [item, item]},
            {"format": "seamline-batch-v1", "comparisons": [item, dict(item, name="bad", contract="missing")]},
            {"format": "seamline-batch-v1", "comparisons": [dict(item, policy=None)]},
            {"format": "seamline-batch-v1", "comparisons": [dict(item, unexpected=1)]},
            {"format": "seamline-batch-v1", "comparisons": [item, dict(item, name="bad-policy",
                                                            policy={"bogus": 1})]},
            '{"format":"seamline-batch-v1","comparisons":[],"comparisons":[]}',
            '{"format":"seamline-batch-v1","comparisons":[{"name":"x","policy":NaN}]}',
        ]
        for manifest in bad:
            with self.subTest(manifest=manifest):
                result = self.run_manifest(manifest)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)

    def test_manifest_size_bound(self):
        outcome = self.run_manifest(" " * (1024 * 1024 + 1))
        self.assertEqual(outcome.returncode, 2)
        self.assertIn("byte limit", outcome.stderr)
        self.assertEqual(outcome.stdout, "")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO required")
    def test_nonregular_manifest_fails_before_opening(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "fifo"
            os.mkfifo(path)
            for args in (("compare-batch", path.name), ("verify", "batch", path.name)):
                result = invoke(*args, cwd=folder)
                self.assertEqual(result.returncode, 2)
                self.assertIn("regular file", result.stderr)
                self.assertEqual(result.stdout, "")
