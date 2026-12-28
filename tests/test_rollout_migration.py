"""Native rollout guarantees with independently observed execution boundaries."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from analyze import sha256_json
from test_chain import SOURCE,INTENTS
import rollout_migration as rm


def data():
    a={"contract":"collector","from":"v1","to":"v3","source":SOURCE,"intents":INTENTS,"weight":1}
    return {"format":"seamline-rollout-migration-v1","maxWaveDocuments":2,"maxWaveWeight":2,
            "documents":[a|{"name":"start","dependsOn":[]},
                         a|{"name":"side","dependsOn":["start"]},
                         a|{"name":"fail","dependsOn":["start"],"intents":[INTENTS[0]|{"intent":{}},INTENTS[1]]},
                         a|{"name":"after","dependsOn":["fail"]}]}


class RolloutMigrationTests(unittest.TestCase):
    def test_denied_wave_is_atomic_and_stops_next(self):
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            report=rm.seal_rollout(data())
            self.assertEqual(called.call_count,3)
        g=report["gate"]
        self.assertEqual(g["decision"],"denied")
        self.assertEqual(g["unattempted"],["after"])
        self.assertEqual(g["waveResults"][0]["outputs"][0]["name"],"start")
        self.assertIsNone(g["waveResults"][1]["outputs"])
        self.assertEqual(g["waveResults"][1]["deniedDocuments"],["fail"])
        self.assertTrue(report["waves"][1][0]["report"]["targetAccepted"])
        self.assertTrue(rm.verify_rollout(report)["verified"])
        report["gate"]["waveResults"][1]["outputs"]=[]
        del report["receipt"]["reportSHA256"]
        report["receipt"]["reportSHA256"]=sha256_json(report)
        with self.assertRaises(ValueError):rm.verify_rollout(report)

    def test_all_allowed_and_blocked_without_transformations(self):
        m=data();m["documents"][2]["intents"]=INTENTS
        r=rm.seal_rollout(m)
        self.assertEqual(r["gate"]["decision"],"allowed")
        self.assertEqual([w["decision"] for w in r["gate"]["waveResults"]],["allowed"]*3)
        self.assertEqual(r["gate"]["unattempted"],[])
        for dep in (["missing"],["after"]):
            m=data();m["documents"][0]["dependsOn"]=dep
            with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
                r=rm.seal_rollout(m)
                called.assert_not_called()
            self.assertEqual(r["gate"]["decision"],"blocked")
            self.assertEqual(set(r["gate"]["unattempted"]),{"start","side","fail","after"})
        bad=data();bad["documents"][-1]["intents"]=[]
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            with self.assertRaises((ValueError,RuntimeError)):rm.seal_rollout(bad)
            called.assert_not_called()

    def test_native_gate_rejects_misalignment_and_continuation(self):
        r=rm.seal_rollout(data())
        wrong=copy.deepcopy(r["waves"])
        wrong[0][0]["name"]="after"
        with self.assertRaises((ValueError,RuntimeError)):rm.native_gate(r["plan"],wrong)
        wrong=copy.deepcopy(r["waves"])
        wrong.append([{"name":"after","report":wrong[0][0]["report"]}])
        with self.assertRaises((ValueError,RuntimeError)):rm.native_gate(r["plan"],wrong)

    def test_native_cross_document_guards(self):
        m=data();m["documents"][2]["intents"]=INTENTS
        check={"dependency":"start","consumerPath":["batch","size"],
               "dependencyPath":["batch","size"],"operator":"equal"}
        m["documents"][1]["requires"]=[check]
        allowed=rm.seal_rollout(m)
        self.assertEqual(allowed["gate"]["decision"],"allowed")
        m["documents"][1]["requires"]=[check|{"consumerPath":["replicas"],"operator":"at-least"}]
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            denied=rm.seal_rollout(m)
            self.assertEqual(called.call_count,3)
        wave=denied["gate"]["waveResults"][1]
        self.assertEqual(wave["decision"],"denied")
        self.assertIsNone(wave["outputs"])
        self.assertEqual(wave["deniedDocuments"],[])
        self.assertEqual(wave["violations"][0]["reason"],"below-minimum")
        self.assertEqual(denied["gate"]["unattempted"],["after"])
        self.assertTrue(rm.verify_rollout(denied)["verified"])
        denied["gate"]["waveResults"][1]["violations"][0]["reason"]="unequal"
        del denied["receipt"]["reportSHA256"]
        denied["receipt"]["reportSHA256"]=sha256_json(denied)
        with self.assertRaises(ValueError):rm.verify_rollout(denied)
        for path,operator,reason in [(["missing"],"equal","missing-field"),(["kind"],"at-least","non-numeric"),(["replicas"],"equal","unequal"),(["replicas","not-a-field"],"equal","missing-field")]:
            m["documents"][1]["requires"]=[check|{"consumerPath":path,"operator":operator}]
            r=rm.seal_rollout(m)
            self.assertEqual(r["gate"]["waveResults"][1]["violations"][0]["reason"],reason)
        for requirements in ([check|{"dependency":"after"}],[check]*17):
            m["documents"][1]["requires"]=requirements
            with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
                with self.assertRaises((RuntimeError,ValueError)):rm.seal_rollout(m)
                called.assert_not_called()

    def test_native_wave_and_cumulative_edit_policy(self):
        m=data();m["documents"][2]["intents"]=INTENTS
        m["policy"]={"maxEditsPerWave":10,"maxCumulativeEdits":20,"protectedFields":[]}
        accepted=rm.seal_rollout(m)
        self.assertEqual(accepted["gate"]["decision"],"allowed")
        rows=accepted["gate"]["waveResults"]
        self.assertEqual([r["editCount"] for r in rows],[5,10,5])
        self.assertEqual([r["cumulativeEdits"] for r in rows],[5,15,20])
        self.assertTrue(rm.verify_rollout(accepted)["verified"])
        for changes,kind,unattempted in [
            ({"maxEditsPerWave":9},"wave-edit-budget",["after"]),
            ({"maxCumulativeEdits":14},"cumulative-edit-budget",["after"]),
            ({"protectedFields":["retry.attempts"]},"protected-field",["side","fail","after"]),
        ]:
            with self.subTest(kind=kind):
                m["policy"]={"maxEditsPerWave":10,"maxCumulativeEdits":20,"protectedFields":[]}|changes
                with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
                    denied=rm.seal_rollout(m)
                    self.assertEqual(called.call_count,4-len(unattempted))
                g=denied["gate"]
                self.assertEqual(g["decision"],"denied")
                self.assertEqual(g["unattempted"],unattempted)
                self.assertIsNone(g["waveResults"][-1]["outputs"])
                self.assertEqual(g["waveResults"][-1]["policyViolations"][0]["kind"],kind)
                self.assertTrue(rm.verify_rollout(denied)["verified"])
        tampered=copy.deepcopy(accepted)
        tampered["gate"]["waveResults"][1]["cumulativeEdits"]=0
        del tampered["receipt"]["reportSHA256"]
        tampered["receipt"]["reportSHA256"]=sha256_json(tampered)
        with self.assertRaises(ValueError):rm.verify_rollout(tampered)
        m["policy"]={"maxEditsPerWave":-1,"maxCumulativeEdits":20,"protectedFields":[]}
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            with self.assertRaises((RuntimeError,ValueError)):rm.seal_rollout(m)
            called.assert_not_called()

    def test_cli_from_unrelated_cwd(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"manifest.json";report=Path(td)/"report.json"
            source.write_text(json.dumps(data()))
            cli=ROOT/"bin/seamline"
            r=subprocess.run([str(cli),"migrate-rollout",str(source)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,3,r.stderr)
            report.write_text(r.stdout)
            result=subprocess.run([str(cli),"verify","rollout-migration",str(report)],cwd=td,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,3,result.stderr)
            self.assertTrue(json.loads(result.stdout)["verified"])


    def test_native_gate_requires_every_linked_dependency_to_precede_its_consumer(self):
        plan={"status":"ready","waves":[{"index":1,"documents":["a"],"weight":1},
                                       {"index":2,"documents":["b"],"weight":1}],"unresolved":[]}
        def outcome(name):
            return {"name":name,"report":{"targetAccepted":True,"output":{"value":1},
                                            "failedStep":None,"steps":[]}}
        waves=[[outcome("a")],[outcome("b")]]
        req={"consumer":"b","dependency":"a","consumerPath":["value"],
             "dependencyPath":["value"],"operator":"equal","linked":True}
        self.assertEqual(rm.native_gate(plan,waves,[req])["decision"],"allowed")
        for invalid in (req|{"dependency":"missing"},req|{"consumer":"missing"},
                        req|{"consumer":"a","dependency":"b"},req|{"dependency":"b"}):
            with self.subTest(requirement=invalid),self.assertRaises((ValueError,RuntimeError)):
                rm.native_gate(plan,waves,[invalid])

    def test_native_ready_gate_rejects_duplicate_planned_documents(self):
        plan={"status":"ready","waves":[{"index":1,"documents":["a"],"weight":1},
                                       {"index":2,"documents":["a"],"weight":1}],"unresolved":[]}
        row={"name":"a","report":{"targetAccepted":True,"output":{"value":1},"failedStep":None,"steps":[]}}
        with self.assertRaises((ValueError,RuntimeError)):
            rm.native_gate(plan,[[row],[row]])


    def test_native_gate_rejects_inconsistent_plan_state_and_wave_numbering(self):
        ready={"status":"ready","waves":[{"index":1,"documents":["a"],"weight":1}],"unresolved":[]}
        row={"name":"a","report":{"targetAccepted":True,"output":{"value":1},"failedStep":None,"steps":[]}}
        self.assertEqual(rm.native_gate(ready,[[row]])["decision"],"allowed")
        variants=[
            (ready|{"unresolved":["b"]},[[row]]),
            (ready|{"waves":[]},[]),
            (ready|{"waves":[{"index":2,"documents":["a"],"weight":1}]},[[row]]),
            (ready|{"waves":[{"index":1,"documents":["a"],"weight":0}]},[[row]]),
            (ready|{"waves":[{"index":1,"documents":[],"weight":1}]},[[]]),
            (ready|{"status":"cyclic"},[]),
            (ready|{"status":"missing-dependency","unresolved":["b"]},[]),
        ]
        for plan,waves in variants:
            with self.subTest(plan=plan),self.assertRaises((RuntimeError,ValueError)):
                rm.native_gate(plan,waves)
        blocked={"status":"cyclic","waves":ready["waves"],"unresolved":["b"]}
        self.assertEqual(rm.native_gate(blocked,[])["decision"],"blocked")


class PackedMigrationTests(unittest.TestCase):
    def test_versioned_wave_packing_is_used_by_real_migration_and_gate(self):
        m=data()
        m["documents"][2]["intents"]=INTENTS
        base=m["documents"][0]
        m["documents"]=[base|{"name":name,"dependsOn":[],"weight":weight}
                        for name,weight in zip(("a","b","c","d"),(3,3,1,1),strict=True)]
        m["maxWaveWeight"]=4
        m["format"]="seamline-rollout-migration-v2"
        r=rm.seal_rollout(m)
        self.assertEqual(r["gate"]["decision"],"allowed")
        self.assertEqual([w["documents"] for w in r["plan"]["waves"]],[["a","c"],["b","d"]])
        self.assertEqual([[d["name"] for d in wave] for wave in r["waves"]],[["a","c"],["b","d"]])
        self.assertTrue(rm.verify_rollout(r)["verified"])
        # Failure inside a packed wave still denies atomically and stops later waves.
        m["documents"][2]["intents"]=[INTENTS[0]|{"intent":{}},INTENTS[1]]
        with patch.object(rm,"seal_chain",wraps=rm.seal_chain) as called:
            failed=rm.seal_rollout(m)
        self.assertEqual(called.call_count,2)
        self.assertEqual(failed["gate"]["decision"],"denied")
        self.assertIsNone(failed["gate"]["waveResults"][0]["outputs"])
        self.assertEqual(failed["gate"]["unattempted"],["b","d"])


class GloballyOptimalMigrationTests(unittest.TestCase):
    def test_v3_native_plan_is_the_actual_gated_wave_sequence(self):
        m=data()
        base=m["documents"][0]
        m["documents"]=[base|{"name":name,"dependsOn":deps,"weight":weight}
                        for name,deps,weight in (("a",[],4),("b",[],4),("c",[],4),("d",["c"],3))]
        m["maxWaveDocuments"]=2
        m["maxWaveWeight"]=9
        m["format"]="seamline-rollout-migration-v3"
        r=rm.seal_rollout(m)
        self.assertEqual(r["plan"]["optimality"]["minimumWaves"],2)
        self.assertEqual(r["gate"]["decision"],"allowed")
        self.assertEqual([[d["name"] for d in wave] for wave in r["waves"]],
                         [wave["documents"] for wave in r["plan"]["waves"]])
        self.assertTrue(rm.verify_rollout(r)["verified"])


class EditAwareMigrationTests(unittest.TestCase):
    def test_planned_edits_improve_actual_policy_but_never_override_native_gate(self):
        base=data()["documents"][0]
        m=data()
        m["documents"]=[base|{"name":name,"dependsOn":[]}
                        for name in ("a","b","c")]
        m["maxWaveDocuments"]=3;m["maxWaveWeight"]=3
        m["policy"]={"maxEditsPerWave":5,"maxCumulativeEdits":15,"protectedFields":[]}
        m["format"]="seamline-rollout-migration-v3"
        denied=rm.seal_rollout(m)
        self.assertEqual(denied["plan"]["optimality"]["minimumWaves"],1)
        self.assertEqual(denied["gate"]["decision"],"denied")
        m["format"]="seamline-rollout-migration-v4"
        m["documents"]=[d|{"plannedEdits":5} for d in m["documents"]]
        allowed=rm.seal_rollout(m)
        self.assertEqual(allowed["plan"]["optimality"]["minimumWaves"],3)
        self.assertEqual(allowed["gate"]["decision"],"allowed")
        self.assertEqual([w["editCount"] for w in allowed["gate"]["waveResults"]],[5,5,5])
        self.assertTrue(rm.verify_rollout(allowed)["verified"])
        m["documents"]=[d|{"plannedEdits":0} for d in m["documents"]]
        actual=rm.seal_rollout(m)
        self.assertEqual(actual["plan"]["optimality"]["plannedEditsByWave"],[0])
        self.assertEqual(actual["gate"]["decision"],"denied")
        self.assertIsNone(actual["gate"]["waveResults"][0]["outputs"])
        self.assertEqual(actual["gate"]["waveResults"][0]["policyViolations"][0]["kind"],"wave-edit-budget")
        self.assertTrue(rm.verify_rollout(actual)["verified"])
