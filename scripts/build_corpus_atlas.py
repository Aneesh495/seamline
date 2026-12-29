"""Export and replay only two bundled collector comparisons."""
import json
from pathlib import Path
import subprocess
import sys

out = Path("web/corpus/data")
out.mkdir(parents=True, exist_ok=True)
for name, old, new in (("forward", "v1", "v2"), ("reverse", "v2", "v1")):
    path = out / (name + ".json")
    raw = subprocess.check_output([sys.executable, "scripts/analyze.py", "--contract", "collector", "--from", old, "--to", new], timeout=180)
    path.write_bytes(raw)
    report = json.loads(raw)
    verified = json.loads(subprocess.check_output([sys.executable, "scripts/analyze.py", "--verify-report", str(path)], timeout=180))
    assert verified["verified"] and verified["reportSHA256"] == report["receipt"]["reportSHA256"]
    assert report["coverage"]["complete"] and report["counts"]["total"] == 384
print("Both 384-witness native CUE comparisons replayed with original receipt verifier.")
