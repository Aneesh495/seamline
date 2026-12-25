"""Native trajectory classification and exact finite corpus controls."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import canonical,sha256_json

def rows(patterns):
    result=[]
    for i,pattern in enumerate(patterns):
        w={"id":i}
        result.append({"id":sha256_json(w),"witness":w,"stages":[
            {"version":f"v{j+1}","accepted":value,
             "rejections":[] if value else [{"field":"batch.size","message":"rejected"}]}
            for j,value in enumerate(pattern)]})
    return result

class TrajectoryTests(unittest.TestCase):
    def test_native_patterns_include_temporary_loss_and_reintroduced_witness(self):
        from trajectory import classify_trajectory
        patterns=[(True,False,True),(False,True,False),(True,True,True),(False,False,False)]
        data=rows(patterns)
        result=classify_trajectory("synthetic",["v1","v2","v3"],data)
        self.assertEqual(result["counts"],{"total":4,"persistent":1,"everAccepted":3,"neverAccepted":1,
            "initialAccepted":2,"finalAccepted":2,"everLostInitial":1,"netLost":0,
            "temporaryLoss":1,"introducedEver":1,"reintroduced":1})
        self.assertEqual(result["rows"][0]["lossEdges"],[1])
        self.assertEqual(result["rows"][0]["gainEdges"],[2])
        self.assertEqual(result["rows"][0]["reintroducedEdges"],[2])
        self.assertEqual(result["rows"][1]["reintroducedEdges"],[])
        self.assertEqual(result["edges"][0]["breakingIDs"],[data[0]["id"]])
        self.assertEqual(result["edges"][0]["introducedIDs"],[data[1]["id"]])
        self.assertEqual(result["edges"][1]["breakingIDs"],[data[1]["id"]])
        self.assertEqual(result["edges"][1]["introducedIDs"],[data[0]["id"]])
        for bad in (data+[data[0]], [data[0]|{"stages":data[0]["stages"][:2]}],
                    [data[0]|{"stages":list(reversed(data[0]["stages"]))}]):
            with self.assertRaises((ValueError,RuntimeError)):classify_trajectory("synthetic",["v1","v2","v3"],bad)
        with self.assertRaises((ValueError,RuntimeError)):classify_trajectory("synthetic",["v1","v1","v3"],data)

    def test_actual_collector_controls_and_single_evaluation_per_stage(self):
        from trajectory import seal_trajectory
        import trajectory
        actual=trajectory.validation
        with patch("trajectory.validation",wraps=actual) as called:
            report=seal_trajectory("collector",["v1","v2","v3"],jobs=8)
        self.assertEqual(called.call_count,3*384+3)
        self.assertEqual(report["coverage"]["expected"],384)
        self.assertEqual(report["referenceWitness"]["batch"]["size"],512)
        self.assertEqual(report["counts"]["persistent"],10)
        for r in report["rows"]:
            w=r["witness"];replicas=w["replicas"];size=w["batch"]["size"];attempts=w["retry"]["attempts"]
            base=1<=replicas<=8 and 0<=attempts
            secure=w["exposure"]=="private" or (w["security"]["tls"] and w["security"]["auth"]=="token")
            expected=(base and size<=4096 and attempts<=5,
                      base and size<=1024 and attempts<=8 and secure,
                      base and size<=512 and attempts<=5 and secure)
            self.assertEqual(tuple(s["accepted"] for s in r["stages"]),expected)
            self.assertEqual(r["lossEdges"],[i for i in range(1,3) if expected[i-1] and not expected[i]])
        self.assertIn("analysis/trajectory.cue",report["receipt"]["sourceFiles"])

    def test_cli_replay_and_rehashed_tampering(self):
        cli=ROOT/"bin/seamline"
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"report.json"
            cmd=[str(cli),"trajectory","--contract","webhook","--versions","v2","v1","--jobs","8"]
            r=subprocess.run(cmd,cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,0,r.stderr)
            report=json.loads(r.stdout);path.write_text(r.stdout)
            verify=[str(cli),"verify","trajectory",str(path),"--jobs","8"]
            v=subprocess.run(verify,cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(v.returncode,0,v.stderr)
            self.assertTrue(json.loads(v.stdout)["verified"])
            report["counts"]["persistent"]+=1
            del report["receipt"]["reportSHA256"]
            report["receipt"]["reportSHA256"]=sha256_json(report)
            path.write_text(canonical(report))
            bad=subprocess.run(verify,cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(bad.returncode,2)
            self.assertEqual(bad.stdout,"")
