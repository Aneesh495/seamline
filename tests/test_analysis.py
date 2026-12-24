"""Independent finite-domain oracle and report-integrity regressions."""

from collections import Counter
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from analyze import analyze, canonical, classify

def oracle(w):
    common = 1 <= w["replicas"] <= 8 and 1 <= w["batch"]["size"] <= 4096
    old = common and 0 <= w["retry"]["attempts"] <= 5
    new = (common and w["batch"]["size"] <= 1024 and 0 <= w["retry"]["attempts"] <= 8
           and (w["exposure"] == "private" or
                (w["security"]["tls"] and w["security"]["auth"] == "token")))
    return old, new

class ReportTests(unittest.TestCase):
    def test_all_declared_witnesses_match_independent_oracle(self):
        report = analyze(4)
        self.assertEqual(report["scope"], "declared-finite-witness-corpus")
        rows = report["rows"]
        self.assertEqual(len(rows), 384)
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        expected = Counter()
        for row in rows:
            self.assertEqual(row["id"], hashlib.sha256(canonical(row["witness"]).encode()).hexdigest())
            old, new = oracle(row["witness"])
            self.assertEqual((row["oldOK"], row["newOK"]), (old, new), row)
            name = {(True, True): "retained", (True, False): "breaking",
                    (False, True): "introduced", (False, False): "outside"}[(old, new)]
            self.assertEqual(row["state"], name)
            expected[name] += 1
        self.assertEqual(report["counts"], {"total": 384, **dict(expected)})
        self.assertEqual(report["verdict"], "breaking-witness-found")

    def test_empty_duplicate_and_tampered_receipts_rejected(self):
        row = {"id": "a" * 64, "witness": {"kind": "collector"}, "oldOK": True, "newOK": False,
               "oldRejections": [], "newRejections": [{"field": "kind", "message": "invalid value"}]}
        cases = ([], [row, row], [dict(row, state="retained")], [dict(row, newRejections=[])],
                 [dict(row, oldRejections=row["newRejections"])])
        for rows in cases:
            with self.subTest(rows=rows), TemporaryDirectory() as directory:
                with self.assertRaises(RuntimeError):
                    classify(rows, Path(directory))

if __name__ == "__main__":
    unittest.main()
