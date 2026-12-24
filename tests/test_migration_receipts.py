"""Exercise receipt identity and native migration replay through the CLI."""

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from analyze import canonical


def cli(*args, root=ROOT):
    env = os.environ.copy()
    if "/" in env.get("CUE", "cue"):
        env["CUE"] = str((ROOT / env["CUE"]).resolve())
    return subprocess.run(
        [sys.executable, "scripts/migrate.py", *args], cwd=root,
        env=env, capture_output=True, text=True, timeout=30,
    )


def reseal(report):
    report["receipt"].pop("reportSHA256")
    report["receipt"]["reportSHA256"] = hashlib.sha256(canonical(report).encode()).hexdigest()


class MigrationReceiptTests(unittest.TestCase):
    def generate(self, contract, source, intent):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "source.json").write_text(canonical(source))
            (path / "intent.json").write_text(canonical(intent))
            result = cli("--contract", contract, "--input", str(path / "source.json"),
                         "--changes", str(path / "intent.json"))
            self.assertIn(result.returncode, (0, 3), result.stderr)
            return result.returncode, json.loads(result.stdout)

    def verify(self, report, *args, root=ROOT):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            path.write_text(report if isinstance(report, str) else canonical(report))
            return cli("--verify-report", str(path), *args, root=root)

    def collector(self):
        source = json.loads((ROOT / "examples/old-valid-new-invalid.json").read_text())
        return self.generate("collector", source, {"batchSize": 1024, "tls": True, "auth": "token"})

    def webhook(self):
        source = json.loads((ROOT / "examples/webhook-migration-source.json").read_text())
        return self.generate("webhook", source, {"timeoutMs": 10000})

    def test_accepted_and_denied_artifacts_replay_without_original_files(self):
        for generate, status in ((self.collector, 0), (self.webhook, 3)):
            with self.subTest(status=status):
                actual, document = generate()
                self.assertEqual(actual, status)
                receipt = document["receipt"]
                self.assertEqual(receipt["format"], "seamline-migration-report-v1")
                self.assertEqual(receipt["cueVersion"], "cue version v0.18.1")
                family = document["comparison"]["contract"]
                self.assertEqual(set(receipt["sourceFiles"]), {
                    "registry/contracts.cue", "scripts/analyze.py", "scripts/migrate.py",
                    f"contracts/{family}.cue", f"migrations/{family}-v1-v2.cue",
                })
                digest = receipt["reportSHA256"]
                result = self.verify(json.dumps(document, indent=3), "--expected-sha256", digest)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(json.loads(result.stdout), {
                    "verified": True, "reportSHA256": digest, "comparison": document["comparison"],
                    "targetAccepted": status == 0,
                })

    def test_rehashed_false_claims_are_not_evidence(self):
        _, original = self.webhook()
        mutations = (
            lambda r: r.update(targetAccepted=True, targetRejections=[]),
            lambda r: r["output"].update(scheme="https"),
            lambda r: r.update(changes=[]),
            lambda r: r["intent"].update(signing="hmac"),
            lambda r: r["comparison"].update(to="v1"),
            lambda r: r.update(unrecognized=True),
            lambda r: r["receipt"]["sourceFiles"].update({"migrations/webhook-v1-v2.cue": "0" * 64}),
            lambda r: r["receipt"].update(cueVersion="cue version v0.0.0"),
            lambda r: r["receipt"].update(extra=True),
        )
        for change in mutations:
            with self.subTest(change=change):
                forged = copy.deepcopy(original)
                change(forged)
                reseal(forged)
                result = self.verify(forged)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertEqual(result.stdout, "")

    def test_tamper_wrong_external_digest_and_invalid_json(self):
        _, report = self.collector()
        bad = copy.deepcopy(report)
        bad["input"]["replicas"] = 3
        for document, args in (
                (bad, ()), (report, ("--expected-sha256", "0" * 64)),
                (report, ("--expected-sha256", "not-a-digest")),
                ('{"receipt":{},"receipt":{}}', ()),
                ('{"receipt":{"number":1e999}}', ()),
                (report, ("--contract", "collector"))):
            with self.subTest(args=args, document_type=type(document)):
                result = self.verify(document, *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_actual_source_drift_rejected_even_when_behavior_is_unchanged(self):
        _, report = self.collector()
        with TemporaryDirectory() as directory:
            work = Path(directory)
            for name in ("scripts", "registry", "contracts", "migrations"):
                shutil.copytree(ROOT / name, work / name)
            target = work / "migrations/collector-v1-v2.cue"
            target.write_text(target.read_text() + "\n// nonsemantic source drift\n")
            result = self.verify(report, root=work)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Source fingerprint mismatch", result.stderr)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO is POSIX only")
    def test_nonregular_report_and_missing_mode_fail_fast(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            os.mkfifo(path)
            result = cli("--verify-report", str(path))
            self.assertEqual(result.returncode, 2)
            self.assertIn("regular JSON file", result.stderr)
        result = cli("--expected-sha256", "0" * 64)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
