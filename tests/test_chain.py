"""Real CUE multi-step migrations and independent receipt rejection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
SOURCE=json.loads((ROOT/"examples/old-valid-new-invalid.json").read_text())
INTENTS=[
    {"from":"v1","to":"v2","intent":{"batchSize":1024,"tls":True,"auth":"token"}},
    {"from":"v2","to":"v3","intent":{"batchSize":512,"retryAttempts":2}},
]

class ChainTests(unittest.TestCase):
    def test_native_two_step_consent_and_replay(self):
        from chain import seal_chain,verify_chain
        report=seal_chain("collector","v1","v3",SOURCE,INTENTS)
        self.assertTrue(report["targetAccepted"])
        self.assertEqual(report["route"],["v1","v2","v3"])
        self.assertEqual(len(report["steps"]),2)
        first,second=report["steps"]
        self.assertEqual(first["input"],SOURCE)
        self.assertEqual(first["output"],second["input"])
        self.assertEqual(report["output"]["batch"]["size"],512)
        self.assertEqual(report["output"]["retry"]["attempts"],2)
        self.assertEqual(report["output"]["security"],{"tls":True,"auth":"token"})
        self.assertEqual(SOURCE["batch"]["size"],2048)
        self.assertTrue(verify_chain(report)["verified"])
        from analyze import sha256_json
        changed=json.loads(json.dumps(report))
        changed["output"]["retry"]["attempts"]=0
        del changed["receipt"]["reportSHA256"]
        changed["receipt"]["reportSHA256"]=sha256_json(changed)
        with self.assertRaises(ValueError):verify_chain(changed)

    def test_missing_reordered_extra_intents_and_denied_intermediate(self):
        from chain import seal_chain
        for intents in (INTENTS[:1],list(reversed(INTENTS)),INTENTS+[INTENTS[-1]],
                        [INTENTS[0]|{"to":"v3"},INTENTS[1]]):
            with self.subTest(intents=intents),self.assertRaises((ValueError,RuntimeError)):
                seal_chain("collector","v1","v3",SOURCE,intents)
        report=seal_chain("collector","v1","v3",SOURCE,[INTENTS[0]|{"intent":{}},INTENTS[1]])
        self.assertFalse(report["targetAccepted"])
        self.assertEqual(report["failedStep"],1)
        self.assertIsNone(report["output"])
        self.assertEqual(len(report["steps"]),1)
        from chain import verify_chain
        self.assertTrue(verify_chain(report)["verified"])
        with self.assertRaises((ValueError,RuntimeError)):
            seal_chain("collector","v1","v3",SOURCE,[INTENTS[0],INTENTS[1]|{"intent":{"replicas":1}}])

    def test_identity_route_and_cli_relocated_paths(self):
        from chain import seal_chain
        report=seal_chain("collector","v1","v1",SOURCE,[])
        self.assertTrue(report["targetAccepted"])
        self.assertEqual(report["output"],SOURCE)
        self.assertEqual(report["steps"],[])
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);s=root/"input.json";i=root/"intents.json";r=root/"report.json"
            s.write_text(json.dumps(SOURCE));i.write_text(json.dumps(INTENTS))
            cli=ROOT/"bin/seamline"
            result=subprocess.run([str(cli),"migrate-route","--contract","collector","--from","v1","--to","v3",
                                   "--input",str(s),"--intents",str(i)],cwd=root,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            r.write_text(result.stdout)
            verify=subprocess.run([str(cli),"verify","chain",str(r)],cwd=root,capture_output=True,text=True,timeout=30)
            self.assertEqual(verify.returncode,0,verify.stderr)
            self.assertTrue(json.loads(verify.stdout)["verified"])
