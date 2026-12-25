"""Version-three reference witness and receipt must bind the actual control."""
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import analyze, receipt_sources, seal_report, comparison_control


class V3ControlTests(unittest.TestCase):
    def test_v3_comparison_uses_declared_common_control(self):
        result=analyze(8,"collector","v2","v3")
        self.assertEqual(result["referenceWitness"]["batch"]["size"],512)
        self.assertEqual(result["coverage"]["expected"],384)
        self.assertEqual(result["counts"]["total"],384)
        self.assertGreater(result["counts"]["breaking"],0)
        self.assertEqual(result["counts"]["introduced"],0)
        for row in result["rows"]:
            w=row["witness"]
            common=(1<=w["replicas"]<=8 and 1<=w["batch"]["size"]<=1024 and
                    0<=w["retry"]["attempts"]<=8 and (w["exposure"]=="private" or
                    (w["security"]["tls"] and w["security"]["auth"]=="token")))
            self.assertEqual(row["oldOK"],common)
            self.assertEqual(row["newOK"],common and w["batch"]["size"]<=512 and w["retry"]["attempts"]<=5)
        self.assertIn("examples/collector-v3-control.json",receipt_sources(result["comparison"],False))
        self.assertNotIn("examples/both-valid.json",receipt_sources(result["comparison"],False))
        sealed=seal_report(result)
        self.assertIn("examples/collector-v3-control.json",sealed["receipt"]["sourceFiles"])

    def test_control_selection_is_direction_independent_and_conflicts_fail(self):
        entry={"control":"legacy.json","versions":{"v1":{},"v2":{"control":"new.json"},
                "v3":{"control":"conflict.json"}}}
        self.assertEqual(comparison_control(entry,"v1","v2"),"new.json")
        self.assertEqual(comparison_control(entry,"v2","v1"),"new.json")
        with self.assertRaisesRegex(ValueError,"conflicting"):
            comparison_control(entry,"v2","v3")
        result=analyze(8,"collector","v3","v2")
        self.assertEqual(result["referenceWitness"]["batch"]["size"],512)
        self.assertEqual(result["counts"]["breaking"],0)
        self.assertGreater(result["counts"]["introduced"],0)

    def test_original_pair_receipt_keeps_historical_control(self):
        sources=receipt_sources({"contract":"collector","from":"v1","to":"v2"},False)
        self.assertIn("examples/both-valid.json",sources)
        self.assertNotIn("examples/collector-v3-control.json",sources)
