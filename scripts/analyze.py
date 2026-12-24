"""Drive actual CUE validation and emit the declaratively computed witness report."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from itertools import product
from math import prod
import os
import re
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

def parse_rejections(stderr):
    """Recognize field-level CUE validation errors; discard volatile source locations."""
    entries = set()
    for line in stderr.splitlines():
        if not line.strip() or line.startswith((" ", "\t")):
            continue
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_.]*): (.+):", line)
        if not match or not match[2].startswith(("conflicting values ", "invalid value ",
                                                  "incomplete value ", "field not allowed")):
            raise RuntimeError("Unexpected CUE validation diagnostic")
        entries.add((match[1], match[2]))
    if not entries:
        raise RuntimeError("CUE rejection without a field-level diagnostic")
    return [{"field": field, "message": message} for field, message in sorted(entries)]

def validation(version, fixture, schema):
    result = run("vet", "-c", "-d", version, str(schema), str(fixture))
    if result.returncode == 0:
        return []
    if result.returncode != 1:
        raise RuntimeError("Unexpected CUE validation failure")
    return parse_rejections(result.stderr)

def accepted(version, fixture, schema):
    return not validation(version, fixture, schema)

def coordinate(witness, name):
    value = witness
    for segment in name.split("."):
        if not isinstance(value, dict) or segment not in value:
            raise RuntimeError(f"Missing declared witness axis: {name}")
        value = value[segment]
    return canonical(value)

def counterexamples(rows, axes, control):
    """Find a minimum Hamming-distance witness per exact rejection-field set."""
    best = {}
    for row in rows:
        if row["state"] != "breaking":
            continue
        fields = tuple(sorted({e["field"] for e in row["newRejections"]}))
        distance = sum(coordinate(row["witness"], name) != coordinate(control, name)
                       for name in axes)
        candidate = (distance, row["id"])
        if fields not in best or candidate < best[fields]:
            best[fields] = candidate
    return [{"rejectedFields": list(fields), "changedAxes": distance, "id": identity}
            for fields, (distance, identity) in sorted(best.items())]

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

    reference = json.loads(control.read_text())
    with TemporaryDirectory(prefix="seamline-") as directory:
        folder = Path(directory)
        def evaluate(item):
            index, witness = item
            encoded = canonical(witness)
            fixture = folder / f"{index}.json"
            fixture.write_text(encoded + "\n")
            old_errors = validation(definitions[0], fixture, schema)
            new_errors = validation(definitions[1], fixture, schema)
            return {"id": hashlib.sha256(encoded.encode()).hexdigest(), "witness": witness,
                    "oldOK": not old_errors, "newOK": not new_errors,
                    "oldRejections": old_errors, "newRejections": new_errors}
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = list(pool.map(evaluate, enumerate(witnesses)))
        report = classify(rows, folder, metadata)
        report["referenceWitness"] = reference
        report["minimalCounterexamples"] = counterexamples(report["rows"], coverage["axes"], reference)
        return report

def load_unique_json(path, label):
    def unique_fields(items):
        fields = {}
        for key, value in items:
            if key in fields:
                raise ValueError(f"duplicate {label} field: {key}")
            fields[key] = value
        return fields

    def reject_constant(value):
        raise ValueError(f"nonfinite {label} number: {value}")

    return json.loads(Path(path).read_text(), object_pairs_hook=unique_fields,
                      parse_constant=reject_constant)

def load_policy(path):
    return load_unique_json(path, "policy")

def evaluate_policy(report, policy):
    """Evaluate explicit policy over the already validated breaking/retained rows."""
    rows = [{key: row[key] for key in ("id", "state", "newRejections")}
            for row in report["rows"]]
    with TemporaryDirectory(prefix="seamline-policy-") as directory:
        request = Path(directory) / "request.json"
        request.write_text(canonical({"request": {"policy": policy, "rows": rows,
                                              "axes": sorted(report["coverage"]["axes"])}}) + "\n")
        return checked_json("export", "analysis/policy.cue", str(request), "-e", "result")

def receipt_sources(comparison, has_policy):
    """Bind the model, witness generator, control and evaluator by exact bytes."""
    entry = registry()[comparison["contract"]]
    paths = [ROOT / REGISTRY, ROOT / "analysis/classification.cue",
             ROOT / "scripts/analyze.py",
             project_file(entry["schemaFile"], "contracts"),
             project_file(entry["domainFile"], "analysis"),
             project_file(entry["control"], "examples")]
    if has_policy:
        paths.append(ROOT / "analysis/policy.cue")
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}

def cue_version():
    version = run("version")
    if version.returncode or not version.stdout.strip():
        raise RuntimeError("Unable to identify CUE runtime")
    return version.stdout.splitlines()[0]

def sha256_json(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def seal_report(report, policy=None):
    """Create a content receipt, not a signature or proof of global compatibility."""
    if "receipt" in report:
        raise ValueError("Report already has a receipt")
    receipt = {"format": "seamline-report-v1", "cueVersion": cue_version(),
               "sourceFiles": receipt_sources(report["comparison"], policy is not None),
               "policyInput": policy}
    sealed = {**report, "receipt": receipt}
    receipt["reportSHA256"] = sha256_json(sealed)
    return sealed

def verify_report(report, jobs=4, expected_sha256=None):
    """Check exact source/receipt binding, then replay the complete native CUE corpus.

    A self-consistent hash alone cannot certify acceptance decisions. An optional
    independently acquired digest additionally binds the identity of the artifact.
    """
    if not isinstance(report, dict) or not isinstance(report.get("receipt"), dict):
        raise ValueError("Missing compatibility report receipt")
    receipt = report["receipt"]
    if set(receipt) != {"format", "cueVersion", "sourceFiles", "policyInput", "reportSHA256"}:
        raise ValueError("Unknown or incomplete receipt fields")
    if receipt["format"] != "seamline-report-v1":
        raise ValueError("Unsupported report receipt format")
    digest = receipt["reportSHA256"]
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid report digest")
    unsigned = {**report, "receipt": {key: value for key, value in receipt.items()
                                      if key != "reportSHA256"}}
    if sha256_json(unsigned) != digest:
        raise ValueError("Report digest mismatch")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Report differs from independently supplied digest")

    comparison = report.get("comparison")
    if (not isinstance(comparison, dict) or set(comparison) != {"contract", "from", "to"}
            or not all(isinstance(value, str) for value in comparison.values())):
        raise ValueError("Invalid report comparison")
    policy = receipt["policyInput"]
    contracts = registry()
    if comparison["contract"] not in contracts:
        raise ValueError("Unknown reported contract")
    versions = contracts[comparison["contract"]]["versions"]
    if comparison["from"] not in versions or comparison["to"] not in versions:
        raise ValueError("Unknown reported version")
    if receipt["sourceFiles"] != receipt_sources(comparison, policy is not None):
        raise ValueError("Source fingerprint mismatch")
    if receipt["cueVersion"] != cue_version():
        raise ValueError("CUE runtime version mismatch")
    if policy is not None and not isinstance(policy, dict):
        raise ValueError("Invalid recorded policy")
    rebuilt = analyze(jobs, comparison["contract"], comparison["from"], comparison["to"])
    if policy is not None:
        rebuilt["policy"] = evaluate_policy(rebuilt, policy)
    if canonical(seal_report(rebuilt, policy)) != canonical(report):
        raise ValueError("Report differs from native CUE replay")
    return {"verified": True, "reportSHA256": digest, "comparison": comparison,
            "policyPassed": rebuilt["policy"]["passed"] if policy is not None else None}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--contract", default="collector")
    parser.add_argument("--from", dest="old", default="v1")
    parser.add_argument("--to", dest="new", default="v2")
    parser.add_argument("--list-contracts", action="store_true")
    parser.add_argument("--policy", type=Path, help="JSON compatibility gate; exit 3 on policy denial")
    parser.add_argument("--verify-report", type=Path, help="replay a saved report against the local CUE source")
    parser.add_argument("--expected-sha256", help="independent expected digest for --verify-report")
    args = parser.parse_args()
    try:
        if args.verify_report:
            if args.list_contracts or args.policy or (args.contract, args.old, args.new) != ("collector", "v1", "v2"):
                raise ValueError("verify-report uses the comparison and policy in the report")
            if args.expected_sha256 is not None and not re.fullmatch("[0-9a-f]{64}", args.expected_sha256):
                raise ValueError("expected-sha256 must contain 64 lowercase hex digits")
            # Bound resource use before parsing untrusted reports.
            if not args.verify_report.is_file():
                raise ValueError("Report path must be a regular file")
            if args.verify_report.stat().st_size > 64 * 1024 * 1024:
                raise ValueError("Report exceeds 64 MiB verification limit")
            report = verify_report(load_unique_json(args.verify_report, "report"),
                                   args.jobs, args.expected_sha256)
            print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
            return 3 if report["policyPassed"] is False else 0
        if args.expected_sha256 is not None:
            raise ValueError("expected-sha256 requires verify-report")
        if args.list_contracts and args.policy:
            raise ValueError("policy requires a contract comparison")
        policy = load_policy(args.policy) if args.policy else None
        report = registry() if args.list_contracts else analyze(args.jobs, args.contract, args.old, args.new)
        if args.policy:
            report["policy"] = evaluate_policy(report, policy)
        if not args.list_contracts:
            report = seal_report(report, policy)
    except (OSError, ValueError, RuntimeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 3 if args.policy and not report["policy"]["passed"] else 0

if __name__ == "__main__":
    sys.exit(main())
