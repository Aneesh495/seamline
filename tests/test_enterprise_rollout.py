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


class MinimumWaveEnterpriseTests(unittest.TestCase):
    def setUp(self):
        self.manifest=json.loads((ROOT/"examples/minimum-wave-rollout.json").read_text())

    def check_native_plan(self, report, manifest):
        from test_rollout_graph import check_global
        request={"format":"seamline-rollout-graph-v4",
                 "documents":[{k:d[k] for k in ("name","dependsOn","weight","plannedEdits")}
                              for d in manifest["documents"]],
                 "maxWaveDocuments":manifest["maxWaveDocuments"],
                 "maxWaveWeight":manifest["maxWaveWeight"],
                 "maxWavePlannedEdits":manifest["policy"]["maxEditsPerWave"]}
        check_global(request,report["plan"])
        self.assertEqual([[d["name"] for d in w] for w in report["waves"]],
                         [w["documents"] for w in report["plan"]["waves"][:len(report["waves"])]])

    def test_six_document_mixed_family_minimum_and_exact_outputs(self):
        m=self.manifest
        report=rm.seal_rollout(m)
        self.check_native_plan(report,m)
        self.assertEqual(report["plan"]["optimality"]["minimumWaves"],3)
        self.assertEqual(report["plan"]["optimality"]["plannedEditsByWave"],[8]*3)
        self.assertEqual(report["gate"]["decision"],"allowed")
        expected=[["ingest","notify"],["relay","dispatch"],["archive","audit"]]
        expected_outputs={}
        for i,(collector,webhook) in enumerate(expected):
            expected_outputs[collector]={"kind":"collector","exposure":"public","replicas":i+2,
                "batch":{"size":512},"security":{"tls":True,"auth":"token"},"retry":{"attempts":2}}
            expected_outputs[webhook]={"kind":"webhook","scheme":"https","delivery":"async",
                "timeoutMs":10000,"retryAttempts":2,"signing":"hmac"}
        actual={row["name"]:row["output"] for row in report["gate"]["finalOutputs"]}
        self.assertEqual(actual,expected_outputs)
        self.assertEqual([w["cumulativeEdits"] for w in report["gate"]["waveResults"]],[8,16,24])
        self.assertTrue(rm.verify_rollout(report)["verified"])
        # At the same six-document bound, an edit limit of five forbids
        # every pair; verify all six exact BFS levels and actual migration.
        constrained=copy.deepcopy(m);constrained["policy"]["maxEditsPerWave"]=5
        tight=rm.seal_rollout(constrained)
        self.check_native_plan(tight,constrained)
        self.assertEqual(tight["plan"]["optimality"]["minimumWaves"],6)
        self.assertEqual(tight["gate"]["decision"],"allowed")
        self.assertEqual({r["name"]:r["output"] for r in tight["gate"]["finalOutputs"]},expected_outputs)
        self.assertEqual(tight["gate"]["waveResults"][-1]["cumulativeEdits"],24)
        self.assertTrue(rm.verify_rollout(tight)["verified"])
        print("Native six-document mixed rollout: literal 3-wave and 6-wave proofs, six exact output documents")

    def test_integrated_policy_and_dependency_denials_are_atomic(self):
        for case in ("cumulative","dependency","protected","underestimated"):
            with self.subTest(case=case):
                m=copy.deepcopy(self.manifest)
                if case=="cumulative": m["policy"]["maxCumulativeEdits"]=15
                if case=="dependency":m["documents"][3]["requires"][0]["dependencyPath"]=["batch","size"]
                if case=="protected":m["policy"]["protectedFields"].append("retry.attempts")
                if case=="underestimated":
                    m["policy"]["maxEditsPerWave"]=5
                    for d in m["documents"]:d["plannedEdits"]=0
                with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
                    report=rm.seal_rollout(m)
                self.check_native_plan(report,m)
                gate=report["gate"];last=gate["waveResults"][-1]
                self.assertEqual(gate["decision"],"denied")
                self.assertIsNone(gate["finalOutputs"])
                self.assertIsNone(last["outputs"])
                if case in ("cumulative","dependency"):
                    self.assertEqual(called.call_count,4)
                    self.assertEqual(set(gate["unattempted"]),{"archive","audit"})
                else:
                    self.assertEqual(called.call_count,2)
                    self.assertEqual(set(gate["unattempted"]),{"relay","dispatch","archive","audit"})
                if case=="dependency":
                    self.assertEqual(last["violations"][0]["reason"],"below-minimum")
                else:
                    kinds={"cumulative":"cumulative-edit-budget","protected":"protected-field",
                           "underestimated":"wave-edit-budget"}
                    self.assertEqual(last["policyViolations"][0]["kind"],kinds[case])
                self.assertTrue(rm.verify_rollout(report)["verified"])
        # A new outer digest cannot legitimize a forged native proof layer.
        forged=rm.seal_rollout(self.manifest)
        forged["plan"]["optimality"]["completedMasksByWave"][1].append(63)
        del forged["receipt"]["reportSHA256"]
        forged["receipt"]["reportSHA256"]=sha256_json(forged)
        with self.assertRaises(ValueError):rm.verify_rollout(forged)
        print("Native v4 rollout controls: four distinct atomic denials and rehashed proof refusal")
