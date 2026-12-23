"""Drive actual CUE validation and emit the declaratively computed witness report."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CUE = os.environ.get("CUE", "cue")
SCHEMA = "contracts/collector.cue"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def run(*args):
    return subprocess.run([CUE, *args], cwd=ROOT, capture_output=True, text=True, timeout=15)

def checked_json(*args):
    result = run(*args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "CUE evaluation failed")
    return json.loads(result.stdout)

def accepted(version, fixture):
    result = run("vet", "-c", "-d", version, SCHEMA, str(fixture))
    if result.returncode == 0:
        return True
    if result.returncode != 1 or not result.stderr.strip():
        raise RuntimeError("Unexpected CUE validation failure")
    return False

def classify(rows, folder):
    request = folder / "classification.json"
    request.write_text(canonical({"report": {"rows": rows}}) + "\n")
    return checked_json("export", "analysis/classification.cue", str(request), "-e", "report")

def analyze(jobs=4):
    # Do not confuse a broken schema with rejected concrete inputs.
    schema_check = run("eval", SCHEMA)
    if schema_check.returncode:
        raise RuntimeError(schema_check.stderr.strip() or "Contract schema does not compile")
    for version in ("#V1", "#V2"):
        if not accepted(version, ROOT / "examples/both-valid.json"):
            raise RuntimeError("Reference acceptance control failed")
    witnesses = checked_json("export", "analysis/collector-domain.cue", "-e", "witnesses")
    if not witnesses:
        raise RuntimeError("Empty witness domain")
    with TemporaryDirectory(prefix="seamline-") as directory:
        folder = Path(directory)
        def evaluate(item):
            index, witness = item
            encoded = canonical(witness)
            fixture = folder / f"{index}.json"
            fixture.write_text(encoded + "\n")
            return {"id": hashlib.sha256(encoded.encode()).hexdigest(), "witness": witness,
                    "oldOK": accepted("#V1", fixture), "newOK": accepted("#V2", fixture)}
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = list(pool.map(evaluate, enumerate(witnesses)))
        return classify(rows, folder)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    try:
        report = analyze(args.jobs)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
