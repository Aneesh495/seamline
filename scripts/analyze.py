"""Drive actual CUE validation and emit the declaratively computed witness report."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from itertools import product
from math import prod
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CUE = os.environ.get("CUE", "cue")
REGISTRY = "registry/contracts.cue"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def run(*args):
    return subprocess.run([CUE, *args], cwd=ROOT, capture_output=True, text=True, timeout=15)

def checked_json(*args):
    result = run(*args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "CUE evaluation failed")
    return json.loads(result.stdout)

def registry():
    return checked_json("export", REGISTRY, "-e", "registry")

def project_file(relative, directory):
    path = (ROOT / relative).resolve(strict=True)
    if not path.is_relative_to(ROOT / directory) or not path.is_file():
        raise ValueError("registry path is outside its project directory")
    return path

def accepted(version, fixture, schema):
    result = run("vet", "-c", "-d", version, str(schema), str(fixture))
    if result.returncode == 0:
        return True
    if result.returncode != 1 or not result.stderr.strip():
        raise RuntimeError("Unexpected CUE validation failure")
    return False

def classify(rows, folder, metadata=None):
    request = folder / "classification.json"
    request.write_text(canonical({"report": {"rows": rows, **(metadata or {})}}) + "\n")
    return checked_json("export", "analysis/classification.cue", str(request), "-e", "report")

def verify_coverage(witnesses, coverage):
    """Verify the bounded Cartesian declaration instead of trusting its count."""
    axes = coverage["axes"]
    names = sorted(axes)
    encoded_axes = [[canonical(value) for value in axes[name]] for name in names]
    expected = prod(len(values) for values in encoded_axes)
    if (not names or not all(encoded_axes) or expected != coverage["expected"]
            or expected > 100_000 or len(witnesses) != expected):
        raise RuntimeError("Witness count differs from declared finite coverage")
    if any(len(set(values)) != len(values) for values in encoded_axes):
        raise RuntimeError("Duplicate value in declared witness axis")
    expected_combinations = set(product(*encoded_axes))

    def coordinate(witness, name):
        value = witness
        for segment in name.split("."):
            if not isinstance(value, dict) or segment not in value:
                raise RuntimeError(f"Missing declared witness axis: {name}")
            value = value[segment]
        return canonical(value)

    for witness in witnesses:
        identity = tuple(coordinate(witness, name) for name in names)
        if identity not in expected_combinations:
            raise RuntimeError("Duplicate or out-of-domain witness combination")
        expected_combinations.remove(identity)
    if expected_combinations:
        raise RuntimeError("Declared witness combinations were not generated")
    digest = hashlib.sha256(canonical(coverage).encode()).hexdigest()
    return {**coverage, "domainSHA256": digest}

def analyze(jobs=4, contract="collector", old="v1", new="v2"):
    contracts = registry()
    if contract not in contracts:
        raise ValueError(f"unknown contract: {contract}")
    entry = contracts[contract]
    versions = entry["versions"]
    if old not in versions or new not in versions:
        raise ValueError(f"unknown version for {contract}: {old} -> {new}")
    schema = project_file(entry["schemaFile"], "contracts")
    domain = project_file(entry["domainFile"], "analysis")
    control = project_file(entry["control"], "examples")
    definitions = (versions[old]["definition"], versions[new]["definition"])

    # A schema or selector error is not evidence that all inputs are rejected.
    schema_check = run("eval", str(schema))
    if schema_check.returncode:
        raise RuntimeError(schema_check.stderr.strip() or "Contract schema does not compile")
    for version in definitions:
        if not accepted(version, control, schema):
            raise RuntimeError("Reference acceptance control failed")
    domain_data = checked_json("export", str(domain))
    witnesses, coverage = domain_data["witnesses"], domain_data["coverage"]
    metadata = {"comparison": {"contract": contract, "from": old, "to": new},
                "coverage": verify_coverage(witnesses, coverage)}

    with TemporaryDirectory(prefix="seamline-") as directory:
        folder = Path(directory)
        def evaluate(item):
            index, witness = item
            encoded = canonical(witness)
            fixture = folder / f"{index}.json"
            fixture.write_text(encoded + "\n")
            return {"id": hashlib.sha256(encoded.encode()).hexdigest(), "witness": witness,
                    "oldOK": accepted(definitions[0], fixture, schema), "newOK": accepted(definitions[1], fixture, schema)}
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = list(pool.map(evaluate, enumerate(witnesses)))
        return classify(rows, folder, metadata)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--contract", default="collector")
    parser.add_argument("--from", dest="old", default="v1")
    parser.add_argument("--to", dest="new", default="v2")
    parser.add_argument("--list-contracts", action="store_true")
    args = parser.parse_args()
    try:
        report = registry() if args.list_contracts else analyze(args.jobs, args.contract, args.old, args.new)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
