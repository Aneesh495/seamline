"""Independent dependency, wave capacity and native replay controls."""
import json
from itertools import combinations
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


def packed_oracle(data):
    done=set();waves=[]
    while len(done)<len(data["documents"]):
        ready=[d for d in data["documents"] if d["name"] not in done and set(d["dependsOn"])<=done]
        choices=[docs for k in range(len(ready)+1) for docs in combinations(ready,k)
                 if k<=data["maxWaveDocuments"] and sum(d["weight"] for d in docs)<=data["maxWaveWeight"]]
        chosen=max(choices,key=lambda docs:(len(docs),sum(d["weight"] for d in docs)))
        if not chosen:break
        names=[d["name"] for d in chosen]
        done.update(names);waves.append({"index":len(waves)+1,"documents":names,
                                         "weight":sum(d["weight"] for d in chosen)})
    return waves


class PackedRolloutGraphTests(unittest.TestCase):
    def test_exact_local_pack_and_unchanged_v1(self):
        from rollout import evaluate_graph
        q=request([node("a",weight=3),node("b",weight=3),node("c"),node("d")],2,4)
        prior=evaluate_graph(q)
        self.assertEqual(prior["waves"],oracle(q))
        self.assertEqual(len(prior["waves"]),3)
        q["format"]="seamline-rollout-graph-v2"
        actual=evaluate_graph(q)
        self.assertEqual(actual["waves"],packed_oracle(q))
        self.assertEqual([w["documents"] for w in actual["waves"]],[["a","c"],["b","d"]])
        self.assertEqual(evaluate_graph(q)["waves"],actual["waves"])
        # Higher weight wins equal-cardinality, but tie on weight keeps earlier input.
        tie=request([node("a",weight=1),node("b",weight=2),node("c",weight=2)],1,2)
        tie["format"]=q["format"]
        self.assertEqual(evaluate_graph(tie)["waves"][0]["documents"],["b"])

    def test_native_packing_matches_ordered_subset_oracle(self):
        from rollout import evaluate_graph
        rng=random.Random(1950)
        checked=0
        for i in range(24):
            nodes=[]
            for j in range(1+i%8):
                nodes.append(node(f"n{j}",[d["name"] for d in nodes if rng.random()<.27],rng.randint(1,4)))
            rng.shuffle(nodes)
            q=request(nodes,rng.randint(1,4),rng.randint(4,7))
            q["format"]="seamline-rollout-graph-v2"
            got=evaluate_graph(q)
            self.assertEqual(got["status"],"ready")
            self.assertEqual(got["waves"],packed_oracle(q))
            checked+=1
        print(f"Native packed rollout: {checked} seeded DAG plans match exhaustive subset oracle")

    def test_v2_cycle_and_exact_cli_receipt(self):
        from rollout import evaluate_graph,seal_graph,verify_graph
        q=request([node("a",["b"]),node("b",["a"]),node("root")],2,4)
        q["format"]="seamline-rollout-graph-v2"
        r=evaluate_graph(q)
        self.assertEqual(r["status"],"cyclic")
        self.assertEqual(r["cycleWitness"][0],r["cycleWitness"][-1])
        q["documents"]=[node("left"),node("right",["left"])]
        report=seal_graph(q)
        self.assertTrue(verify_graph(report)["verified"])
        report["request"]["format"]="seamline-rollout-graph-v1"
        report["plan"]["waves"].reverse()
        report["receipt"].pop("reportSHA256")
        report["receipt"]["reportSHA256"]=sha256_json(report)
        with self.assertRaises(ValueError):verify_graph(report)


def global_layers(data):
    """Literal set-based proof layers, independent of native bit arithmetic."""
    nodes=data["documents"]
    index={d["name"]:i for i,d in enumerate(nodes)}
    names=set(index)
    def mask(done):
        return sum(2**index[n] for n in done)
    layers=[{frozenset()}]
    while frozenset(names) not in layers[-1]:
        following=set()
        for done in layers[-1]:
            ready=[d for d in nodes if d["name"] not in done and set(d["dependsOn"])<=done]
            for k in range(1,min(len(ready),data["maxWaveDocuments"])+1):
                for wave in combinations(ready,k):
                    if (sum(d["weight"] for d in wave)<=data["maxWaveWeight"] and
                            sum(d.get("plannedEdits",0) for d in wave)<=data.get("maxWavePlannedEdits",1000000)):
                        following.add(done|frozenset(d["name"] for d in wave))
        if not following:
            raise ValueError("No complete schedule")
        layers.append(following)
    return [sorted(mask(done) for done in layer) for layer in layers]


def check_global(data,actual):
    expected=global_layers(data)
    proof=actual["optimality"]
    assert actual["status"]=="ready"
    expected_proof={"format":"seamline-minimum-waves-v1","minimumWaves":len(expected)-1,
                    "documentOrder":[d["name"] for d in data["documents"]],
                    "completedMasksByWave":expected}
    if "maxWavePlannedEdits" in data:
        edits={d["name"]:d["plannedEdits"] for d in data["documents"]}
        expected_proof["plannedEditBudget"]=data["maxWavePlannedEdits"]
        expected_proof["plannedEditsByWave"]=[sum(edits[name] for name in w["documents"]) for w in actual["waves"]]
        assert all(x<=data["maxWavePlannedEdits"] for x in expected_proof["plannedEditsByWave"])
    assert proof==expected_proof
    assert len(actual["waves"])==len(expected)-1
    docs={d["name"]:d for d in data["documents"]}
    done=set()
    for i,wave in enumerate(actual["waves"],1):
        selected=wave["documents"]
        assert wave["index"]==i and len(selected)==len(set(selected)) and not done.intersection(selected)
        assert 0<len(selected)<=data["maxWaveDocuments"]
        assert all(set(docs[name]["dependsOn"])<=done for name in selected)
        assert wave["weight"]==sum(docs[name]["weight"] for name in selected)<=data["maxWaveWeight"]
        done.update(selected)
    assert done==set(docs)


class GlobalRolloutGraphTests(unittest.TestCase):
    def test_native_global_optimum_beats_local_packing_and_rejects_forgery(self):
        from rollout import evaluate_graph,seal_graph,verify_graph
        q=request([node("a",weight=4),node("b",weight=4),node("c",weight=4),
                   node("d",["c"],3)],2,9)
        q["format"]="seamline-rollout-graph-v2"
        self.assertEqual(len(evaluate_graph(q)["waves"]),3)
        q["format"]="seamline-rollout-graph-v3"
        report=seal_graph(q)
        check_global(q,report["plan"])
        self.assertEqual(len(report["plan"]["waves"]),2)
        self.assertTrue(verify_graph(report)["verified"])
        # A plausible shorter-layer certificate must not survive exact native replay.
        report["plan"]["optimality"]["completedMasksByWave"][1].append(15)
        del report["receipt"]["reportSHA256"]
        report["receipt"]["reportSHA256"]=sha256_json(report)
        with self.assertRaises(ValueError):verify_graph(report)

    def test_native_global_layers_match_independent_ready_subset_bfs(self):
        from rollout import evaluate_graph
        import time
        rng=random.Random(2050)
        checked=0
        start=time.perf_counter()
        for i in range(18):
            nodes=[]
            for j in range(1+i%6):
                nodes.append(node(f"n{j}",[d["name"] for d in nodes if rng.random()<.24],rng.randint(1,4)))
            rng.shuffle(nodes)
            q=request(nodes,rng.randint(1,4),rng.randint(4,8))
            q["format"]="seamline-rollout-graph-v3"
            check_global(q,evaluate_graph(q))
            checked+=1
        dense=request([node(f"n{i}") for i in range(6)],6,6)
        dense["format"]="seamline-rollout-graph-v3"
        check_global(dense,evaluate_graph(dense))
        print(f"Native global rollout: {checked+1} literal BFS layer certificates matched, cohort {time.perf_counter()-start:.3f}s")

    def test_v3_keeps_missing_and_cycle_diagnostics_and_rejects_over_bound(self):
        from rollout import evaluate_graph
        for nodes,status in [([node("a",["absent"])],"missing-dependency"),
                             ([node("a",["b"]),node("b",["a"]),node("root")],"cyclic")]:
            q=request(nodes);q["format"]="seamline-rollout-graph-v3"
            actual=evaluate_graph(q)
            self.assertEqual(actual["status"],status)
            self.assertNotIn("optimality",actual)
        q=request([node(f"n{i}") for i in range(7)],2,3)
        q["format"]="seamline-rollout-graph-v3"
        with self.assertRaises((ValueError,RuntimeError)):evaluate_graph(q)


class PlannedEditRolloutGraphTests(unittest.TestCase):
    def test_native_edit_budget_changes_global_wave_count_and_matches_literal_layers(self):
        from rollout import evaluate_graph
        nodes=[node(name,weight=1) for name in ("a","b","c","d")]
        q=request(nodes,4,4)
        q["format"]="seamline-rollout-graph-v3"
        self.assertEqual(len(evaluate_graph(q)["waves"]),1)
        q["format"]="seamline-rollout-graph-v4"
        q["maxWavePlannedEdits"]=3
        q["documents"]=[d|{"plannedEdits":count} for d,count in zip(nodes,(2,2,1,1))]
        actual=evaluate_graph(q)
        check_global(q,actual)
        self.assertEqual(len(actual["waves"]),2)
        self.assertEqual(actual["optimality"]["plannedEditsByWave"],[3,3])
        rng=random.Random(2051)
        for i in range(9):
            ds=[]
            for j in range(1+i%6):
                ds.append(node(f"n{j}",[d["name"] for d in ds if rng.random()<.3],rng.randint(1,3))|
                          {"plannedEdits":rng.randint(0,3)})
            q=request(ds,rng.randint(1,4),rng.randint(3,6))
            q["format"]="seamline-rollout-graph-v4";q["maxWavePlannedEdits"]=rng.randint(3,6)
            check_global(q,evaluate_graph(q))
        print("Native edit-aware rollout: 10 literal constrained BFS certificates matched")

    def test_missing_or_infeasible_edit_estimates_are_rejected_and_old_format_stays_strict(self):
        from rollout import evaluate_graph
        q=request([node("a")])
        q["format"]="seamline-rollout-graph-v4";q["maxWavePlannedEdits"]=1
        with self.assertRaises((ValueError,RuntimeError)):evaluate_graph(q)
        q["documents"][0]["plannedEdits"]=2
        with self.assertRaises((ValueError,RuntimeError)):evaluate_graph(q)
        q["documents"][0]["plannedEdits"]=1
        check_global(q,evaluate_graph(q))
        q["format"]="seamline-rollout-graph-v3"
        with self.assertRaises((ValueError,RuntimeError)):evaluate_graph(q)
