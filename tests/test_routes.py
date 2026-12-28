"""Native route selection is compared with an independent bounded DFS oracle."""
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))


def graph(versions, edges, start, end):
    return {"versions":versions,"edges":[{"from":a,"to":b} for a,b in edges],"from":start,"to":end}


def oracle(request):
    successors={v:[] for v in request["versions"]}
    for edge in request["edges"]:
        successors[edge["from"]].append(edge["to"])
    routes=[]
    cycles=[]
    def walk(path):
        for nxt in successors[path[-1]]:
            if nxt==path[0]:
                cycles.append(path+[nxt])
            if nxt not in path:
                walk(path+[nxt])
        if path[0]==request["from"] and path[-1]==request["to"]:
            routes.append(path)
    for start in request["versions"]:
        walk([start])
    return routes,cycles


class RouteTests(unittest.TestCase):
    def test_graph_cycles_ambiguity_absence_and_identity(self):
        from routes import evaluate_graph
        vertices=["v1","v2","v3"]
        for edges,start,end,status in [
            ([("v1","v2"),("v2","v3")],"v1","v3","unique"),
            ([("v1","v2"),("v2","v3"),("v1","v3")],"v1","v3","ambiguous"),
            ([("v1","v2")],"v1","v3","absent"),
            ([("v1","v2")],"v2","v2","unique"),
            ([("v1","v2"),("v2","v1")],"v1","v3","cyclic"),
            ([("v3","v3")],"v1","v2","cyclic"),
        ]:
            request=graph(vertices,edges,start,end)
            with self.subTest(status=status,edges=edges):
                result=evaluate_graph(request)
                expected,cycles=oracle(request)
                self.assertEqual(result["status"],status)
                self.assertEqual({tuple(x) for x in result["candidates"]},{tuple(x) for x in expected})
                if cycles:
                    self.assertIn(result["cycleWitness"],cycles)
                else:self.assertIsNone(result["cycleWitness"])
                self.assertEqual(result["route"],expected[0] if status=="unique" else None)

    def test_seeded_graphs_and_invalid_shape(self):
        from routes import evaluate_graph
        rng=random.Random(202612250920)
        vertices=[f"v{i}" for i in range(1,6)]
        pairs=[(a,b) for a in vertices for b in vertices if a!=b]
        for i in range(24):
            edges=[(a,b) for a,b in pairs if rng.random()<.14]
            req=graph(vertices,edges,vertices[0],vertices[-1])
            result=evaluate_graph(req);routes,cycles=oracle(req)
            self.assertEqual({tuple(x) for x in result["candidates"]},{tuple(x) for x in routes})
            self.assertEqual(result["status"],"cyclic" if cycles else "unique" if len(routes)==1 else "ambiguous" if routes else "absent")
        for bad in (graph(["v1","v1"],[],"v1","v1"),
                    graph(["v1","v2"],[("v1","v3")],"v1","v2"),
                    graph(["v1","v2"],[("v1","v2"),("v1","v2")],"v1","v2"),
                    graph(["v1","v2"],[],"v3","v2")):
            with self.assertRaises((RuntimeError,ValueError)):evaluate_graph(bad)

    def test_maximum_dense_graph_and_over_limit(self):
        from routes import evaluate_graph
        vertices=[f"v{i}" for i in range(1,7)]
        edges=[(a,b) for a in vertices for b in vertices if a!=b]
        request=graph(vertices,edges,"v1","v6")
        result=evaluate_graph(request)
        paths,cycles=oracle(request)
        self.assertEqual(result["status"],"cyclic")
        self.assertEqual(len(result["candidates"]),65)
        self.assertEqual({tuple(x) for x in result["candidates"]},{tuple(x) for x in paths})
        self.assertIn(result["cycleWitness"],cycles)
        with self.assertRaises((RuntimeError,ValueError)):
            evaluate_graph(graph(vertices+["v7"],[],"v1","v7"))


    def test_route_candidates_and_cycle_witness_are_order_independent(self):
        from routes import evaluate_graph
        vertices=["v1","v2","v3","v4"]
        for edges in ([
            ("v1","v2"),("v1","v3"),("v2","v4"),("v3","v4")
        ],[
            ("v1","v2"),("v2","v1"),("v3","v4"),("v4","v3")
        ]):
            original=graph(vertices,edges,"v1","v4")
            expected=evaluate_graph(original)
            for reordered in (graph(list(reversed(vertices)),list(reversed(edges)),"v1","v4"),
                              graph(vertices[2:]+vertices[:2],edges[1:]+edges[:1],"v1","v4")):
                with self.subTest(reordered=reordered):
                    self.assertEqual(evaluate_graph(reordered),expected)

    def test_registered_collector_and_cli(self):
        from routes import registered_route
        out=registered_route("collector","v1","v3")
        self.assertEqual(out["route"],["v1","v2","v3"])
        self.assertEqual(out["status"],"unique")
        r=subprocess.run([str(ROOT/"bin/seamline"),"route","--contract","collector","--from","v1","--to","v3"],
                         capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)["route"],out["route"])
