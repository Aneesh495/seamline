"""Clean, user-facing install and exact offline receipt replay."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CUE = str(Path(os.environ.get("CUE", ROOT / ".build/cue")).resolve())
VERSION = "0.2.0-preview"


class DistributionTests(unittest.TestCase):
    def command(self, cli, *args, cwd, cue=CUE):
        env = dict(os.environ, CUE=cue)
        return subprocess.run([str(cli), *args], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=120)

    def package(self, archive):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/package.py"), str(archive)],
                                capture_output=True, text=True, timeout=30,
                                env=dict(os.environ, PYTHONWARNINGS="error::FutureWarning"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_runtime_pin_and_user_help(self):
        cli = ROOT / "bin/seamline"
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            missing = str(home / "absent")
            for args in (("--help",), ("--version",), ("compare", "--help"), ("migrate", "--help"),
                         ("verify", "--help"), ("compare-batch", "--help"), ("route", "--help")):
                result = self.command(cli, *args, cwd=home, cue=missing)
                self.assertEqual(result.returncode, 0, result.stderr)
            for args in (("compare", "--list-contracts"), ("unknown",), ("verify", "unknown", "x")):
                result = self.command(cli, *args, cwd=home, cue=missing)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)

            wrong = home / "wrong-cue"
            wrong.write_text("#!/bin/sh\nprintf 'cue version v0.0.0\\n'\n")
            wrong.chmod(0o755)
            result = self.command(cli, "compare", "--list-contracts", cwd=home, cue=str(wrong))
            self.assertEqual(result.returncode, 2)
            self.assertIn("v0.18.1", result.stderr)

    def test_source_manifest_has_every_standard_test(self):
        listed=set((ROOT/"scripts/package-files.txt").read_text().splitlines())
        actual={p.relative_to(ROOT).as_posix() for p in (ROOT/"tests").glob("test_*.py")}
        self.assertEqual(actual,{p for p in listed if p.startswith("tests/test_") and p.endswith(".py")})
        self.assertIn("tests/test_migration_typed_diff.py",listed)

    def test_reproducible_archive_contains_exact_runtime_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            a, b = home / "a.tar.gz", home / "b.tar.gz"
            self.package(a)
            self.package(b)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            checksum = a.with_name(a.name + ".sha256")
            self.assertEqual(checksum.read_text().split()[0], hashlib.sha256(a.read_bytes()).hexdigest())
            with tarfile.open(a) as tar:
                members = tar.getmembers()
                names = [m.name for m in members]
                prefix = f"seamline-{VERSION}/"
                self.assertEqual(names, sorted(names))
                self.assertEqual(len(names), len(set(names)))
                self.assertTrue(all(m.isfile() and m.name.startswith(prefix) and m.mtime == 0
                                    and m.uid == 0 and m.gid == 0 for m in members))
                self.assertFalse(any("/.git/" in n or "/.build/" in n or "__pycache__" in n for n in names))
                for name in ("scripts/analyze.py", "scripts/migrate.py", "scripts/batch.py", "registry/contracts.cue",
                             "migrations/webhook-v1-v2.cue", "analysis/classification.cue"):
                    self.assertEqual(tar.extractfile(prefix + name).read(), (ROOT / name).read_bytes())
                self.assertEqual(tar.getmember(prefix + "bin/seamline").mode, 0o755)
                self.assertIn(prefix + "LICENSE", names)

    def test_installed_chain_and_route_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);archive=root/"chain.tar.gz"
            self.package(archive)
            with tarfile.open(archive) as tar:
                tar.extractall(root,filter="data")
            cli=root/f"seamline-{VERSION}"/"bin/seamline"
            report=self.command(cli,"migrate-route","--contract","collector","--from","v1","--to","v3",
                                "--input",str(ROOT/"examples/old-valid-new-invalid.json"),
                                "--intents",str(ROOT/"examples/collector-chain-intents.json"),cwd=root)
            self.assertEqual(report.returncode,0,report.stderr)
            result=json.loads(report.stdout)
            self.assertTrue(result["targetAccepted"])
            path=root/"chain.json";path.write_text(report.stdout)
            verified=self.command(cli,"verify","chain",str(path),"--expected-sha256",
                                  result["receipt"]["reportSHA256"],cwd=root)
            self.assertEqual(verified.returncode,0,verified.stderr)
            self.assertTrue(json.loads(verified.stdout)["verified"])

    def test_packager_does_not_replace_existing_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            for existing in ("distribution.tar.gz", "distribution.tar.gz.sha256"):
                path = home / existing
                path.write_text("keep me")
                result = subprocess.run([sys.executable, str(ROOT / "scripts/package.py"),
                                         str(home / "distribution.tar.gz")],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(path.read_text(), "keep me")
                other = home / ("distribution.tar.gz.sha256" if existing == "distribution.tar.gz"
                                else "distribution.tar.gz")
                self.assertFalse(other.exists())
                path.unlink()

    def test_verify_cannot_override_explicit_receipt_path(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            cli = ROOT / "bin/seamline"
            for kind in ("compare", "migration", "batch"):
                result = self.command(cli, "verify", kind, "one.json", "--verify-report", "two.json", cwd=home)
                self.assertEqual(result.returncode, 2)
                self.assertIn("unrecognized arguments", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_installed_command_preserves_caller_paths_and_replays(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            archive = home / "distribution.tar.gz"
            self.package(archive)
            install = home / "install"
            install.mkdir()
            with tarfile.open(archive) as tar:
                tar.extractall(install, filter="data")
            installed = install / f"seamline-{VERSION}"
            bin_dir = home / "bin"
            bin_dir.mkdir()
            cli = bin_dir / "seamline"
            cli.symlink_to(installed / "bin/seamline")
            work = home / "unrelated working directory"
            work.mkdir()
            for name in ("webhook-migration-source.json", "webhook-migration-intent.json",
                         "policy-strict.json", "batch-webhook.json"):
                (work / name).write_bytes((ROOT / "examples" / name).read_bytes())

            # A runtime override relative to the caller must continue to work
            # even though the CUE evaluator runs inside the installation root.
            relative_cue = os.path.relpath(CUE, work)
            result = self.command(cli, "compare", "--contract", "webhook", "--policy", "policy-strict.json",
                                  cwd=work, cue=relative_cue)
            self.assertEqual(result.returncode, 3, result.stderr)
            report = json.loads(result.stdout)
            (work / "compare.json").write_text(result.stdout)
            check = self.command(cli, "verify", "compare", "compare.json", "--expected-sha256",
                                 report["receipt"]["reportSHA256"], cwd=work, cue=relative_cue)
            self.assertEqual(check.returncode, 3, check.stderr)
            self.assertTrue(json.loads(check.stdout)["verified"])
            self.assertFalse(json.loads(check.stdout)["policyPassed"])

            args = ("--contract", "webhook", "--input", "webhook-migration-source.json",
                    "--changes", "webhook-migration-intent.json")
            result = self.command(cli, "migrate", *args, cwd=work, cue=relative_cue)
            self.assertEqual(result.returncode, 0, result.stderr)
            candidate = json.loads(result.stdout)
            (work / "candidate.json").write_text(result.stdout)
            check = self.command(cli, "verify", "migration", "candidate.json", "--expected-sha256",
                                 candidate["receipt"]["reportSHA256"], cwd=work, cue=relative_cue)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertTrue(json.loads(check.stdout)["verified"])

            batch = self.command(cli, "compare-batch", "batch-webhook.json", cwd=work, cue=relative_cue)
            self.assertEqual(batch.returncode, 3, batch.stderr)
            (work / "batch.json").write_text(batch.stdout)
            batch_report = json.loads(batch.stdout)
            replay = self.command(cli, "verify", "batch", "batch.json", "--expected-sha256",
                                  batch_report["receipt"]["batchSHA256"], cwd=work, cue=relative_cue)
            self.assertEqual(replay.returncode, 3, replay.stderr)
            self.assertEqual(json.loads(replay.stdout)["decision"], "denied")

            # Direct development and installed workflows use exactly the same
            # source-bound receipt, not an install-path-dependent fingerprint.
            direct = subprocess.run([sys.executable, str(ROOT / "scripts/migrate.py"), *args],
                                    cwd=work, env=dict(os.environ, CUE=CUE),
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(direct.returncode, 0, direct.stderr)
            self.assertEqual(json.loads(direct.stdout), candidate)
            self.assertEqual((work / "webhook-migration-source.json").read_bytes(),
                             (ROOT / "examples/webhook-migration-source.json").read_bytes())
