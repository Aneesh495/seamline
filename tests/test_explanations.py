"""Compiler diagnostics and minimal corpus counterexample certificates."""
from pathlib import Path
import sys
import unittest
from collections import defaultdict
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze import analyze, parse_rejections, canonical


class ExplanationsTests(unittest.TestCase):
    def test_diagnostics_are_stable_and_fail_closed(self):
        first = 'security.tls: conflicting values true and false:\n    /tmp/a/1.json:1:2\n    ./contracts/collector.cue:34:10\n'
        second = first.replace('/tmp/a/1.json', '/tmp/b/50.json')
        self.assertEqual(parse_rejections(first), parse_rejections(second))
        self.assertEqual(parse_rejections(first), [
            {"field": "security.tls", "message": "conflicting values true and false"}])
        for err in ('', 'unknown flag: --oops\n', 'failed to load package: foo\n',
                    first + 'unexpected internal error\n'):
            with self.subTest(err=err), self.assertRaises(RuntimeError):
                parse_rejections(err)

    def test_representatives_are_exact_nearest_corpus_witnesses(self):
        control = json.loads((ROOT / "examples/webhook-both-valid.json").read_text())
        report = analyze(4, "webhook", "v1", "v2")
        groups = defaultdict(list)
        for row in report["rows"]:
            self.assertEqual(not row["oldOK"], bool(row["oldRejections"]))
            self.assertEqual(not row["newOK"], bool(row["newRejections"]))
            for diagnostic in row["oldRejections"] + row["newRejections"]:
                self.assertIn(diagnostic["field"], report["coverage"]["axes"])
                self.assertNotIn("/tmp/", diagnostic["message"])
            if row["state"] == "breaking":
                group = tuple(sorted({r["field"] for r in row["newRejections"]}))
                distance = sum(canonical(row["witness"][a]) != canonical(control[a])
                               for a in report["coverage"]["axes"])
                groups[group].append((distance, row["id"]))
        actual = {tuple(r["rejectedFields"]): (r["changedAxes"], r["id"])
                  for r in report["minimalCounterexamples"]}
        self.assertEqual(actual, {k: min(v) for k, v in groups.items()})
        self.assertIn(("timeoutMs",), actual)
        self.assertIn(("scheme", "signing"), actual)
        self.assertTrue(all(d > 0 for d, _ in actual.values()))

    def test_job_count_does_not_change_report(self):
        self.assertEqual(analyze(1, "webhook"), analyze(4, "webhook"))
