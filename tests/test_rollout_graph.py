"""Independent dependency, wave capacity and native replay controls."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import sha256_json

def node(name,depends=(),weight=1):
    return {"name":name,"dependsOn":list(depends),"weight":weight}

def request(nodes,limit=2,budget=3):
    return {"format":"seamline-rollout-graph-v1","documents":nodes,
            "maxWaveDocuments":limit,"maxWaveWeight":budget}

def oracle(data):
    done=set();waves=[]
    while len(done)<len(data["documents"]):
        ready=[d for d in data["documents"] if d["name"] not in done and set(d["dependsOn"])<=done]
        chosen=[];total=0
        for d in ready:
            if len(chosen)==data["maxWaveDocuments"] or total+d["weight"]>data["maxWaveWeight"]:break
            chosen.append(d["name"]);total+=d["weight"]
        if not chosen:break
        done.update(chosen);waves.append({"index":len(waves)+1,"documents":chosen,"weight":total})
    return waves

class RolloutGraphTests(unittest.TestCase):
    def test_native_budget_order_and_seeded_dag_against_oracle(self):
        from rollout import evaluate_graph
        data=request([node("a",weight=2),node("b",weight=2),node("c",["a"]),node("d",["b","c"])])
        r=evaluate_graph(data)
        self.assertEqual(r["status"],"ready")
        self.assertEqual(r["waves"],oracle(data))
        self.assertEqual([w["documents"] for w in r["waves"]],[["a"],["b","c"],["d"]])
        rng=random.Random(1120)
        for _ in range(20):
            nodes=[]
            for j in range(rng.randrange(1,9)):
                nodes.append(node(f"n{j}",[d["name"] for d in nodes if rng.random()<.35],rng.randint(1,3)))
            rng.shuffle(nodes)
            q=request(nodes,rng.randint(1,3),rng.randint(3,6))
            got=evaluate_graph(q)
            self.assertEqual(got["status"],"ready")
            self.assertEqual(got["waves"],oracle(q))

    def test_missing_dependencies_and_explicit_cycle_witness(self):
        from rollout import evaluate_graph
        r=evaluate_graph(request([node("a",["absent"]),node("root")]))
        self.assertEqual(r["status"],"missing-dependency")
        self.assertEqual(r["missingDependencies"],[{"name":"a","dependency":"absent"}])
        self.assertEqual(r["waves"],[])
        d=request([node("a",["b"]),node("root"),node("b",["a"]),node("after",["a"])])
        r=evaluate_graph(d)
        self.assertEqual(r["status"],"cyclic")
        self.assertEqual(r["unresolved"],["a","b","after"])
        cycle=r["cycleWitness"]
        self.assertEqual(cycle[0],cycle[-1])
        edges={x["name"]:x["dependsOn"] for x in d["documents"]}
        self.assertTrue(all(b in edges[a] for a,b in zip(cycle,cycle[1:])))
        self.assertEqual(evaluate_graph(request([node("self",["self"])]))["cycleWitness"],["self","self"])
        for bad in (request([node("a"),node("a")]),request([node("a",weight=4)]),request([]),request([node("a",["b","b"])])):
            with self.assertRaises((ValueError,RuntimeError)):evaluate_graph(bad)

    def test_exact_report_and_cli_replay(self):
        from rollout import seal_graph,verify_graph
        d=request([node("left"),node("right",["left"])])
        r=seal_graph(d)
        self.assertTrue(verify_graph(r)["verified"])
        r["plan"]["waves"].reverse();r["receipt"].pop("reportSHA256")
        r["receipt"]["reportSHA256"]=sha256_json(r)
        with self.assertRaises(ValueError):verify_graph(r)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/"graph.json";p.write_text(json.dumps(d))
            cli=ROOT/"bin/seamline"
            out=subprocess.run([str(cli),"rollout-plan",str(p)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(out.returncode,0,out.stderr)
            receipt=root/"receipt.json";receipt.write_text(out.stdout)
            check=subprocess.run([str(cli),"verify","rollout-plan",str(receipt)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(check.returncode,0,check.stderr)
            self.assertTrue(json.loads(check.stdout)["verified"])
