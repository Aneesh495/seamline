"""Native atomic consent gate across independently replayable document chains."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import canonical,sha256_json
from test_chain import SOURCE,INTENTS

def manifest():
    return {"format":"seamline-chain-batch-v1","documents":[
        {"name":"accepted","contract":"collector","from":"v1","to":"v3","source":SOURCE,"intents":INTENTS},
        {"name":"denied","contract":"collector","from":"v1","to":"v3","source":SOURCE,
         "intents":[INTENTS[0]|{"intent":{}},INTENTS[1]]},
    ]}

class ChainBatchTests(unittest.TestCase):
    def test_atomic_native_denial_and_exact_replay(self):
        from chain_batch import seal_chain_batch,verify_chain_batch
        data=manifest()
        report=seal_chain_batch(data)
        self.assertEqual(report["gate"]["decision"],"denied")
        self.assertEqual(report["gate"]["counts"],{"accepted":1,"denied":1})
        self.assertEqual(report["gate"]["deniedDocuments"],["denied"])
        self.assertIsNone(report["gate"]["outputs"])
        self.assertTrue(report["documents"][0]["report"]["targetAccepted"])
        self.assertFalse(report["documents"][1]["report"]["targetAccepted"])
        self.assertTrue(verify_chain_batch(report)["verified"])
        report["gate"]["outputs"]=[]
        del report["receipt"]["reportSHA256"]
        report["receipt"]["reportSHA256"]=sha256_json(report)
        with self.assertRaises(ValueError):verify_chain_batch(report)
    def test_native_all_accept_and_manifest_preflight(self):
        from chain_batch import seal_chain_batch
        import chain_batch
        data=manifest()
        data["documents"][1]["intents"]=INTENTS
        report=seal_chain_batch(data)
        self.assertEqual(report["gate"]["decision"],"allowed")
        self.assertEqual([x["name"] for x in report["gate"]["outputs"]],["accepted","denied"])
        self.assertEqual([x["output"]["batch"]["size"] for x in report["gate"]["outputs"]],[512,512])
        for bad in (manifest()|{"documents":[data["documents"][0]]*2},
                    manifest()|{"documents":[]},manifest()|{"documents":[data["documents"][0]]*9},
                    manifest()|{"documents":[data["documents"][0],data["documents"][1]|{"intents":[]}]},
                    manifest()|{"documents":[data["documents"][0],data["documents"][1]|{"contract":"missing"}]}):
            with patch("chain_batch.seal_chain",wraps=chain_batch.seal_chain) as called:
                with self.assertRaises((RuntimeError,ValueError)):seal_chain_batch(bad)
                called.assert_not_called()
    def test_relocated_cli_and_denial_receipt_exit(self):
        cli=ROOT/"bin/seamline"
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"manifest.json";report=Path(td)/"report.json"
            source.write_text(json.dumps(manifest()))
            r=subprocess.run([str(cli),"migrate-batch",str(source)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,3,r.stderr)
            report.write_text(r.stdout)
            v=subprocess.run([str(cli),"verify","chain-batch",str(report)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(v.returncode,3,v.stderr)
            self.assertTrue(json.loads(v.stdout)["verified"])
