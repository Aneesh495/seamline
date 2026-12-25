"""Named contract versions and declared finite witness coverage."""
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze import analyze, registry


def webhook_oracle(w):
    common = 100 <= w["timeoutMs"] <= 30000 and 0 <= w["retryAttempts"] <= 5
    old = common and w["retryAttempts"] <= 2
    new = (common and w["timeoutMs"] <= 10000 and
           (w["delivery"] == "sync" or (w["scheme"] == "https" and w["signing"] == "hmac")))
    return old, new


class RegistryTests(unittest.TestCase):
    def test_registry_lists_versioned_contract_families(self):
        registered = registry()
        self.assertEqual(set(registered), {"collector", "webhook"})
        self.assertEqual(set(registered["collector"]["versions"]), {"v1", "v2", "v3"})
        self.assertEqual(set(registered["webhook"]["versions"]), {"v1", "v2"})

    def test_webhook_forward_and_reverse_match_independent_oracle(self):
        forward = analyze(4, "webhook", "v1", "v2")
        reverse = analyze(4, "webhook", "v2", "v1")
        self.assertEqual(forward["comparison"], {"contract": "webhook", "from": "v1", "to": "v2"})
        self.assertEqual(reverse["comparison"], {"contract": "webhook", "from": "v2", "to": "v1"})
        self.assertEqual(forward["coverage"]["expected"], 128)
        self.assertEqual(forward["coverage"]["evaluated"], 128)
        self.assertTrue(forward["coverage"]["complete"])
        counts = Counter()
        for f, r in zip(forward["rows"], reverse["rows"], strict=True):
            self.assertEqual(f["id"], r["id"])
            old, new = webhook_oracle(f["witness"])
            self.assertEqual((f["oldOK"], f["newOK"]), (old, new))
            self.assertEqual((r["oldOK"], r["newOK"]), (new, old))
            counts[{(True, True): "retained", (True, False): "breaking",
                    (False, True): "introduced", (False, False): "outside"}[(old, new)]] += 1
        self.assertEqual(forward["counts"], {"total": 128, **dict(counts)})
        self.assertEqual(forward["counts"]["breaking"], reverse["counts"]["introduced"])
        self.assertGreater(forward["counts"]["breaking"], 0)
        self.assertGreater(forward["counts"]["introduced"], 0)

    def test_unknown_contract_or_version_fails_instead_of_misclassifying(self):
        for args in (("missing", "v1", "v2"), ("collector", "v0", "v2")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                analyze(2, *args)

    def test_coverage_rejects_equal_count_but_incomplete_cartesian_product(self):
        from analyze import verify_coverage
        declared = {"axes": {"service.mode": ["sync", "async"], "retry": [0, 1]},
                    "expected": 4}
        good = [{"service": {"mode": mode}, "retry": retry}
                for mode in ("sync", "async") for retry in (0, 1)]
        result = verify_coverage(good, declared)
        self.assertEqual(len(result["domainSHA256"]), 64)
        cases = (
            good[:-1] + [dict(good[0], retry=2)],
            good[:-1] + [good[0]],
            good[:-1] + [{"service": {}, "retry": 1}],
        )
        for broken in cases:
            with self.subTest(broken=broken), self.assertRaises(RuntimeError):
                verify_coverage(broken, declared)

    def test_cli_can_discover_and_select_named_contract(self):
        def run(*args):
            return subprocess.run([sys.executable, "scripts/analyze.py", *args], cwd=ROOT,
                                  capture_output=True, text=True, env=os.environ, timeout=90)
        result = run("--list-contracts")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(json.loads(result.stdout)), {"collector", "webhook"})
        invalid = run("--contract", "webhook", "--from", "bogus")
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("unknown version", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
