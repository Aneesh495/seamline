"""External workspace support is offline, relocatable, and replay-bound."""
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/seamline"
EXAMPLE = ROOT / "examples/workspaces/retention"


def call(*args, cwd=ROOT, env=None):
    return subprocess.run([str(CLI), *map(str, args)], cwd=cwd, env=env or os.environ,
                          capture_output=True, text=True, timeout=60)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.workspace = self.home / "workspace with spaces"
        shutil.copytree(EXAMPLE, self.workspace)

    def compare(self, workspace=None):
        return call("compare", "--workspace", workspace or self.workspace,
                    "--contract", "retention", cwd=self.home)

    def assert_invalid(self, result, message=None):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        if message:
            self.assertIn(message, result.stderr)

    def test_third_contract_is_native_and_independent_of_workspace_location(self):
        listed = call("compare", "--workspace", self.workspace, "--list-contracts")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(set(json.loads(listed.stdout)), {"retention"})
        result = self.compare()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["counts"], {"total": 10, "retained": 2, "breaking": 6,
                                            "introduced": 0, "outside": 2})
        for row in report["rows"]:
            w = row["witness"]
            self.assertEqual(row["oldOK"], 1 <= w["days"] <= 90)
            self.assertEqual(row["newOK"], 1 <= w["days"] <= 30 and w["mode"] == "sync")
        self.assertIn("workspace/contracts/retention.cue", report["receipt"]["sourceFiles"])
        moved = self.home / "moved"
        shutil.copytree(self.workspace, moved)
        self.assertEqual(self.compare(moved).stdout, result.stdout)
        saved = self.home / "report.json"
        saved.write_text(result.stdout)
        replay = call("verify", "compare", saved, "--workspace", moved, cwd=self.home)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertTrue(json.loads(replay.stdout)["verified"])
        self.assert_invalid(call("verify", "compare", saved))
        with (moved / "contracts/retention.cue").open("a") as stream:
            stream.write("// identical model but different source bytes\n")
        self.assert_invalid(call("verify", "compare", saved, "--workspace", moved),
                            "Source fingerprint mismatch")

    def test_workspace_batch_and_replay_bind_each_contract(self):
        manifest = self.home / "manifest.json"
        manifest.write_text(json.dumps({"format": "seamline-batch-v1", "comparisons": [
            {"name": "retention", "contract": "retention", "from": "v1", "to": "v2"}]}))
        result = call("compare-batch", manifest, "--workspace", self.workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = self.home / "batch.json"
        saved.write_text(result.stdout)
        replay = call("verify", "batch", saved, "--workspace", self.workspace)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(json.loads(replay.stdout)["decision"], "unassessed")
        self.assert_invalid(call("verify", "batch", saved))

    def test_explicit_policy_denial_is_replayed_with_external_workspace(self):
        policy = self.home / "strict.json"
        policy.write_text('{"maxBreaking":0,"minRetained":1,"prohibitedFields":[]}')
        result = call("compare", "--workspace", self.workspace, "--contract", "retention",
                      "--policy", policy)
        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report["policy"]["passed"], False)
        saved = self.home / "denied.json"
        saved.write_text(result.stdout)
        replay = call("verify", "compare", saved, "--workspace", self.workspace,
                      "--expected-sha256", report["receipt"]["reportSHA256"])
        self.assertEqual(replay.returncode, 3, replay.stderr)
        self.assertTrue(json.loads(replay.stdout)["verified"])

    def test_workspace_source_snapshot_rejects_midflight_mutation(self):
        # The wrapper only mutates the original, never the snapshot. Native
        # CUE must still run, but no successful report may escape on drift.
        cue = str(Path(os.environ.get("CUE", ROOT / ".build/cue")).resolve())
        wrapper = self.home / "cue-wrapper"
        original = self.workspace / "contracts/retention.cue"
        wrapper.write_text("#!/bin/sh\n"
                           'if [ "$1" = vet ]; then printf "// mutation\\n" >> '
                           + shlex.quote(str(original)) + "; fi\nexec "
                           + shlex.quote(cue) + ' "$@"\n')
        wrapper.chmod(0o755)
        result = call("compare", "--workspace", self.workspace, "--contract", "retention",
                      env=dict(os.environ, CUE=str(wrapper)))
        self.assert_invalid(result, "Workspace sources changed during evaluation")

    def test_workspace_rejects_parent_symlink_oversized_file_and_duplicate_control(self):
        contracts = self.workspace / "contracts"
        relocated = self.home / "external"
        contracts.rename(relocated)
        contracts.symlink_to(relocated, target_is_directory=True)
        self.assert_invalid(self.compare())
        contracts.unlink()
        relocated.rename(contracts)
        model = contracts / "retention.cue"
        original = model.read_bytes()
        model.write_bytes(original + b" " * (1024 * 1024))
        self.assert_invalid(self.compare(), "Workspace source exceeds")
        model.write_bytes(original)
        (self.workspace / "examples/reference.json").write_text('{"days":1,"days":2,"mode":"sync"}')
        self.assert_invalid(self.compare(), "duplicate workspace control field")

    def test_workspace_rejects_path_escape_and_expression_selectors(self):
        registry = self.workspace / "registry/contracts.cue"
        original = registry.read_text()
        for needle, replacement in (("contracts/retention.cue", "../retention.cue"),
                                    ("#V1", "#V1 & {mode: \"sync\"}")):
            # Keep the invalid selector syntactically valid CUE.
            registry.write_text(original.replace(needle, replacement.replace('"', '\\"')))
            self.assert_invalid(self.compare())
        registry.write_text(original)
        escaped = self.home / "foreign.cue"
        escaped.write_text((self.workspace / "contracts/retention.cue").read_text())
        (self.workspace / "contracts/retention.cue").unlink()
        (self.workspace / "contracts/retention.cue").symlink_to(escaped)
        self.assert_invalid(self.compare())

    def test_workspace_rejects_nonregular_control_and_remote_module(self):
        control = self.workspace / "examples/reference.json"
        raw = control.read_bytes()
        control.unlink()
        os.mkfifo(control)
        self.assert_invalid(self.compare())
        control.unlink()
        control.write_bytes(raw)
        model = self.workspace / "contracts/retention.cue"
        model.write_text('package retention\nimport "example.invalid/contracts"\n#V1: contracts.V1\n#V2: contracts.V2\n')
        self.assert_invalid(self.compare())


if __name__ == "__main__":
    unittest.main()
