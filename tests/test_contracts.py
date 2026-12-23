"""Exercise the actual pinned CUE compiler using concrete contract witnesses."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CUE = os.environ.get("CUE", "cue")

def run(*args):
    return subprocess.run([CUE, *args], cwd=ROOT, text=True, capture_output=True, timeout=10)

class ContractTests(unittest.TestCase):
    def test_schema_compiles(self):
        result = run("eval", "contracts/collector.cue")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_four_compatibility_classes(self):
        for name, old, new in (
            ("old-valid-new-invalid", True, False),
            ("new-valid-old-invalid", False, True),
            ("both-valid", True, True),
            ("neither-valid", False, False),
        ):
            for version, expected in (("#V1", old), ("#V2", new)):
                with self.subTest(name=name, version=version):
                    result = run("vet", "-c", "-d", version, "contracts/collector.cue", f"examples/{name}.json")
                    self.assertEqual(result.returncode == 0, expected, result.stderr)

if __name__ == "__main__":
    unittest.main()
