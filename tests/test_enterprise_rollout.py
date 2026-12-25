"""Representative mixed-family acceptance with independent expected outputs."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import sha256_json
import rollout_migration as rm

class EnterpriseRolloutTests(unittest.TestCase):
    def setUp(self):
        self.manifest=json.loads((ROOT/"examples/enterprise-rollout.json").read_text())

    def test_complete_four_wave_mixed_contracts_and_exact_replay(self):
        report=rm.seal_rollout(self.manifest)
        gate=report["gate"]
        expected=[["ingest","notify"],["relay","dispatch"],["archive","audit"],["export","finalize"]]
        self.assertEqual([w["documents"] for w in report["plan"]["waves"]],expected)
        self.assertEqual([w["weight"] for w in report["plan"]["waves"]],[3]*4)
        self.assertEqual(gate["decision"],"allowed")
        for i,w in enumerate(gate["waveResults"]):
            self.assertEqual(w["editCount"],8)
            self.assertEqual(w["cumulativeEdits"],8*(i+1))
            self.assertEqual(w["violations"],[])
            self.assertEqual(w["policyViolations"],[])
            self.assertEqual(w["outputs"],[
                {"name":expected[i][0],"output":{"kind":"collector","exposure":"public","replicas":i+2,
                 "batch":{"size":512},"security":{"tls":True,"auth":"token"},"retry":{"attempts":2}}},
                {"name":expected[i][1],"output":{"kind":"webhook","scheme":"https","delivery":"async",
                 "timeoutMs":10000,"retryAttempts":2,"signing":"hmac"}}])
        self.assertEqual(gate["unattempted"],[])
        self.assertEqual(gate["finalOutputs"],[o for w in gate["waveResults"] for o in w["outputs"]])
        self.assertTrue(rm.verify_rollout(report)["verified"])

    def test_third_wave_dependency_and_change_budget_denials(self):
        m=copy.deepcopy(self.manifest)
        m["documents"][5]["requires"][0]["dependencyPath"]=["batch","size"]
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            report=rm.seal_rollout(m)
            self.assertEqual(called.call_count,6)
        gate=report["gate"]
        self.assertEqual(gate["decision"],"denied")
        self.assertIsNone(gate["finalOutputs"])
        self.assertEqual(gate["unattempted"],["export","finalize"])
        self.assertIsNone(gate["waveResults"][2]["outputs"])
        self.assertEqual(gate["waveResults"][2]["violations"],[
            {"consumer":"audit","dependency":"relay","operator":"at-least","reason":"below-minimum"}])
        self.assertEqual(gate["waveResults"][2]["policyViolations"],[])
        self.assertTrue(rm.verify_rollout(report)["verified"])
        m=copy.deepcopy(self.manifest);m["policy"]["maxCumulativeEdits"]=23
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            denied=rm.seal_rollout(m)
            self.assertEqual(called.call_count,6)
        g=denied["gate"]
        self.assertEqual(g["unattempted"],["export","finalize"])
        self.assertIsNone(g["finalOutputs"])
        self.assertEqual(g["waveResults"][2]["policyViolations"],[
            {"kind":"cumulative-edit-budget","observed":24,"limit":23}])
        self.assertIsNone(g["waveResults"][2]["outputs"])
        self.assertTrue(rm.verify_rollout(denied)["verified"])
        tampered=copy.deepcopy(denied)
        tampered["gate"]["waveResults"][2]["policyViolations"]=[]
        del tampered["receipt"]["reportSHA256"]
        tampered["receipt"]["reportSHA256"]=sha256_json(tampered)
        with self.assertRaises(ValueError):rm.verify_rollout(tampered)
