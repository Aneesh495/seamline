"""Exercise explicit migration intent against the pinned native compiler."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MigrationTests(unittest.TestCase):
    def call(self, contract, witness, intent):
        with TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.json"
            changes_path = Path(directory) / "intent.json"
            input_path.write_text(json.dumps(witness))
            changes_path.write_text(json.dumps(intent))
            result = subprocess.run(
                [sys.executable, "scripts/migrate.py", "--contract", contract,
                 "--input", str(input_path), "--changes", str(changes_path)],
                cwd=ROOT, capture_output=True, text=True, env=os.environ, timeout=30,
            )
            return result, json.loads(result.stdout) if result.stdout else None

    def test_collector_explicit_changes_preserve_other_fields(self):
        before = json.loads((ROOT / "examples/old-valid-new-invalid.json").read_text())
        original = copy.deepcopy(before)
        result, report = self.call("collector", before,
                                   {"batchSize": 1024, "tls": True, "auth": "token"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, original)
        expected = copy.deepcopy(before)
        expected["batch"]["size"] = 1024
        expected["security"] = {"tls": True, "auth": "token"}
        self.assertTrue(report["targetAccepted"])
        self.assertEqual(report["output"], expected)
        self.assertEqual(report["changes"], [
            {"field": "batch.size", "before": 2048, "after": 1024},
            {"field": "security.tls", "before": False, "after": True},
            {"field": "security.auth", "before": "none", "after": "token"},
        ])

    def test_webhook_migration_does_not_invent_security(self):
        before = {"kind": "webhook", "scheme": "http", "delivery": "async",
                  "timeoutMs": 20000, "retryAttempts": 2, "signing": "none"}
        result, report = self.call("webhook", before, {"timeoutMs": 10000})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse(report["targetAccepted"])
        self.assertEqual(report["output"]["scheme"], "http")
        self.assertEqual(report["output"]["signing"], "none")
        self.assertEqual({x["field"] for x in report["targetRejections"]}, {"scheme", "signing"})
        result, report = self.call("webhook", before,
                                   {"timeoutMs": 10000, "scheme": "https", "signing": "hmac"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(report["targetAccepted"])
        self.assertEqual(report["output"]["retryAttempts"], 2)
        self.assertEqual(report["output"]["delivery"], "async")

    def test_reject_invalid_input_and_unauthorized_intent(self):
        witness = json.loads((ROOT / "examples/both-valid.json").read_text())
        for intent in ({"exposure": "private"}, {"tls": False}, {"batchSize": 2048},
                       {"batchSize": "512"}, {"batchSize": 0}):
            with self.subTest(intent=intent):
                result, report = self.call("collector", witness, intent)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIsNone(report)
        before = dict(witness, replicas=0)
        result, report = self.call("collector", before, {"batchSize": 512})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIsNone(report)

    def test_noop_on_already_compatible_witness(self):
        witness = json.loads((ROOT / "examples/webhook-both-valid.json").read_text())
        result, report = self.call("webhook", witness, {})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["output"], witness)
        self.assertEqual(report["changes"], [])

    def test_expansion_and_unknown_source_fields_are_rejected(self):
        witness = json.loads((ROOT / "examples/both-valid.json").read_text())
        witness["batch"]["size"] = 512
        result, report = self.call("collector", witness, {"batchSize": 1000})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIsNone(report)
        result, report = self.call("collector", dict(witness, extra=True), {})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIsNone(report)

    def test_independent_consent_guard_rejects_consistent_but_unauthorized_change(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from migrate import verify_intent
        source = {"batch": {"size": 1024}, "replicas": 2}
        paths = {"batchSize": "batch.size"}
        with self.assertRaisesRegex(RuntimeError, "unapproved field"):
            verify_intent(source, {"batch": {"size": 512}, "replicas": 3},
                          {"batchSize": 512}, paths)
        with self.assertRaisesRegex(RuntimeError, "did not apply"):
            verify_intent(source, source, {"batchSize": 512}, paths)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            verify_intent(source, source, {"replicas": 3}, paths)

    def test_all_source_valid_finite_witnesses_can_be_explicitly_repaired(self):
        from concurrent.futures import ThreadPoolExecutor
        sys.path.insert(0, str(ROOT / "scripts"))
        from analyze import checked_json
        from migrate import migrate

        def expected_collector(w):
            if not (1 <= w["replicas"] <= 8 and 1 <= w["batch"]["size"] <= 4096
                    and 0 <= w["retry"]["attempts"] <= 5):
                return None
            output = copy.deepcopy(w)
            intent = {}
            if w["batch"]["size"] > 1024:
                intent["batchSize"] = 1024
                output["batch"]["size"] = 1024
            if w["exposure"] == "public":
                if not w["security"]["tls"]:
                    intent["tls"] = True
                    output["security"]["tls"] = True
                if w["security"]["auth"] != "token":
                    intent["auth"] = "token"
                    output["security"]["auth"] = "token"
            return intent, output

        def expected_webhook(w):
            if not (100 <= w["timeoutMs"] <= 30000 and 0 <= w["retryAttempts"] <= 2):
                return None
            output = copy.deepcopy(w)
            intent = {}
            if w["timeoutMs"] > 10000:
                intent["timeoutMs"] = output["timeoutMs"] = 10000
            if w["delivery"] == "async":
                if w["scheme"] == "http":
                    intent["scheme"] = output["scheme"] = "https"
                if w["signing"] == "none":
                    intent["signing"] = output["signing"] = "hmac"
            return intent, output

        cases = []
        for family, oracle in (("collector", expected_collector), ("webhook", expected_webhook)):
            witnesses = checked_json("export", f"analysis/{family}-domain.cue")["witnesses"]
            for witness in witnesses:
                pair = oracle(witness)
                if pair is not None:
                    cases.append((family, witness, *pair))
        self.assertEqual(sum(row[0] == "collector" for row in cases), 48)
        self.assertEqual(sum(row[0] == "webhook" for row in cases), 32)

        def run(case):
            family, witness, intent, expected = case
            return migrate(family, witness, intent), expected
        with ThreadPoolExecutor(max_workers=4) as pool:
            for report, expected in pool.map(run, cases):
                self.assertTrue(report["targetAccepted"])
                self.assertEqual(report["output"], expected)

    def test_native_transformer_that_reports_unapproved_change_fails_closed(self):
        import shutil
        with TemporaryDirectory() as directory:
            work = Path(directory)
            for name in ("scripts", "contracts", "registry", "migrations"):
                shutil.copytree(ROOT / name, work / name)
            transformer = work / "migrations/collector-v1-v2.cue"
            text = transformer.read_text()
            text = text.replace("replicas: request.input.replicas",
                                "replicas: request.input.replicas + 1")
            text = text.replace("changes: [", """changes: [
                {field: "replicas", before: request.input.replicas, after: output.replicas},""")
            transformer.write_text(text)
            intent = work / "intent.json"
            intent.write_text("{}")
            result = subprocess.run(
                [sys.executable, "scripts/migrate.py", "--contract", "collector",
                 "--input", str(ROOT / "examples/both-valid.json"), "--changes", str(intent)],
                cwd=work, capture_output=True, text=True,
                env={**os.environ, "CUE": str(Path(os.environ.get("CUE", "cue")).resolve())}
                if "/" in os.environ.get("CUE", "cue") else os.environ,
                timeout=30,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("unapproved field: replicas", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_invalid_native_result_cannot_override_report_metadata(self):
        import shutil
        with TemporaryDirectory() as directory:
            work = Path(directory)
            for name in ("scripts", "contracts", "registry", "migrations"):
                shutil.copytree(ROOT / name, work / name)
            transformer = work / "migrations/webhook-v1-v2.cue"
            transformer.write_text(transformer.read_text().replace(
                "result: {", 'result: {\n    format: "fake"'))
            intent = work / "intent.json"
            intent.write_text("{}")
            result = subprocess.run(
                [sys.executable, "scripts/migrate.py", "--contract", "webhook",
                 "--input", str(ROOT / "examples/webhook-both-valid.json"), "--changes", str(intent)],
                cwd=work, capture_output=True, text=True,
                env={**os.environ, "CUE": str(Path(os.environ.get("CUE", "cue")).resolve())}
                if "/" in os.environ.get("CUE", "cue") else os.environ,
                timeout=30,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("Invalid CUE migration result shape", result.stderr)
            self.assertFalse(result.stdout)
