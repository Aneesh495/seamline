"""Native cumulative policy consumes real trajectory stages, not aggregates."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import canonical,sha256_json
from test_trajectory import rows

POLICY={"maxEverLostInitial":0,"maxBreakingPerEdge":0,"minPersistent":2,
        "maxReintroduced":0,"prohibitedFields":["batch.size"]}

class TrajectoryPolicyTests(unittest.TestCase):
    def test_cumulative_loss_and_reintroduction_deny_even_when_endpoints_match(self):
        from trajectory import classify_trajectory,evaluate_trajectory_policy
        versions=["v1","v2","v3"]
        data=rows([(True,False,True),(True,True,True),(False,True,True)])
        report=classify_trajectory("synthetic",versions,data)
        report["coverage"]={"axes":{"batch.size":[1,2]}}
        self.assertEqual(report["counts"]["netLost"],0)
        self.assertEqual(report["counts"]["temporaryLoss"],1)
        r=evaluate_trajectory_policy(report,POLICY)
        self.assertFalse(r["passed"])
        self.assertEqual(r["observed"],{"everLostInitial":1,"persistent":1,"reintroduced":1,"maxEdgeBreaking":1})
        self.assertEqual(r["violations"],["cumulative-loss-budget","edge-breaking-budget","persistent-floor",
                                         "reintroduction-budget","prohibited-fields"])
        self.assertEqual(r["prohibitedWitnesses"],[{"id":data[0]["id"],"edge":1,"fields":["batch.size"]}])
        self.assertEqual(r["edgeViolations"],[{"index":1,"from":"v1","to":"v2","breaking":1}])
        relaxed=POLICY|{"maxEverLostInitial":1,"maxBreakingPerEdge":1,"minPersistent":1,"maxReintroduced":1,"prohibitedFields":[]}
        self.assertTrue(evaluate_trajectory_policy(report,relaxed)["passed"])
        # Aggregates on the host cannot override native reconstruction.
        report["counts"]={k:0 for k in report["counts"]}
        report["edges"]=[]
        self.assertEqual(evaluate_trajectory_policy(report,POLICY),r)
        for bad in (POLICY|{"maxEverLostInitial":-1},POLICY|{"prohibitedFields":["unknown"]},
                    POLICY|{"prohibitedFields":["batch.size","batch.size"]}):
            with self.assertRaises((RuntimeError,ValueError)):evaluate_trajectory_policy(report,bad)

    def test_actual_cli_denial_receipt_and_replay(self):
        cli=ROOT/"bin/seamline"
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"policy.json"; report=Path(td)/"report.json"
            p.write_text(json.dumps(POLICY|{"prohibitedFields":["scheme"]}))
            cmd=[str(cli),"trajectory","--contract","webhook","--versions","v1","v2","--jobs","8","--policy",str(p)]
            r=subprocess.run(cmd,cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,3,r.stderr)
            data=json.loads(r.stdout);self.assertFalse(data["policy"]["passed"])
            self.assertIn("analysis/trajectory-policy.cue",data["receipt"]["sourceFiles"])
            self.assertEqual(data["receipt"]["policyInput"],json.loads(p.read_text()))
            report.write_text(r.stdout)
            v=subprocess.run([str(cli),"verify","trajectory",str(report),"--jobs","8"],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(v.returncode,3,v.stderr)
            self.assertTrue(json.loads(v.stdout)["verified"])
            data["policy"]["passed"]=True
            del data["receipt"]["reportSHA256"];data["receipt"]["reportSHA256"]=sha256_json(data)
            report.write_text(canonical(data))
            bad=subprocess.run([str(cli),"verify","trajectory",str(report),"--jobs","8"],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(bad.returncode,2)
            self.assertEqual(bad.stdout,"")
