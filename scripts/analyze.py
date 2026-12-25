"""Drive actual CUE validation and emit the declaratively computed witness report."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from itertools import product
from math import prod
import os
import re
from pathlib import Path
import subprocess
import stat
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CUE = os.environ.get("CUE", "cue")
REGISTRY = "registry/contracts.cue"
WORKSPACE = None
MAX_WORKSPACE_FILE = 1024 * 1024
MAX_WORKSPACE_CONTRACTS = 16
WORKSPACE_FIELDS = {
    "schemaFile": r"contracts/[a-z][a-z0-9-]*[.]cue",
    "domainFile": r"analysis/[a-z][a-z0-9-]*[.]cue",
    "control": r"examples/[a-z][a-z0-9-]*[.]json",
}


def workspace_data(root_fd, relative):
    """Read exact bounded bytes without following workspace symlinks or FIFOs."""
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Invalid workspace path")
    parent = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Workspace source must be a regular file")
            if info.st_size > MAX_WORKSPACE_FILE:
                raise ValueError("Workspace source exceeds 1 MiB")
            data = stream.read(MAX_WORKSPACE_FILE + 1)
            if len(data) > MAX_WORKSPACE_FILE:
                raise ValueError("Workspace source exceeds 1 MiB")
            return data
    finally:
        os.close(parent)


def validate_workspace_registry(entries):
    if not isinstance(entries, dict) or not 1 <= len(entries) <= MAX_WORKSPACE_CONTRACTS:
        raise ValueError("Workspace registry requires 1 to 16 named contracts")
    for name, entry in entries.items():
        if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise ValueError("Invalid workspace contract name")
        if not isinstance(entry, dict) or set(entry) != {*WORKSPACE_FIELDS, "versions"}:
            raise ValueError("Workspace registry permits only schema, domain, control and versions")
        for field, pattern in WORKSPACE_FIELDS.items():
            if not isinstance(entry[field], str) or not re.fullmatch(pattern, entry[field]):
                raise ValueError(f"Invalid workspace registry {field}")
        versions = entry["versions"]
        if not isinstance(versions, dict) or not 2 <= len(versions) <= 16:
            raise ValueError("Workspace contract requires 2 to 16 versions")
        for version, definition in versions.items():
            if (not re.fullmatch(r"v[1-9][0-9]*", version) or not isinstance(definition, dict)
                    or set(definition) != {"definition"} or not isinstance(definition["definition"], str)
                    or not re.fullmatch(r"#[A-Z][A-Za-z0-9]*", definition["definition"])):
                raise ValueError("Invalid workspace version definition")


@contextmanager
def workspace_scope(source):
    """Snapshot trusted local model inputs; never load arbitrary workspace scripts.

    Native CUE runs only export/eval/vet, in a fresh directory with an empty
    module cache and registry disabled. All returned source fingerprints are
    relative to this immutable snapshot, not to the caller's absolute path.
    """
    global WORKSPACE
    if source is None:
        yield
        return
    if WORKSPACE is not None:
        raise ValueError("Nested workspace not supported")
    root_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with TemporaryDirectory(prefix="seamline-workspace-") as directory:
            WORKSPACE = Path(directory)
            copied = {}
            def snapshot(relative):
                if relative not in copied:
                    copied[relative] = workspace_data(root_fd, relative)
                    target = WORKSPACE / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(copied[relative])
            try:
                snapshot(REGISTRY)
                entries = registry()
                for entry in entries.values():
                    for field in WORKSPACE_FIELDS:
                        snapshot(entry[field])
                    control = load_unique_json(WORKSPACE / entry["control"], "workspace control")
                    if not isinstance(control, dict):
                        raise ValueError("Workspace control must be a JSON object")
                    canonical(control)
                yield
                if any(workspace_data(root_fd, path) != data for path, data in copied.items()):
                    raise ValueError("Workspace sources changed during evaluation")
            finally:
                WORKSPACE = None
    finally:
        os.close(root_fd)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def run(*args):
    if WORKSPACE is None:
        return subprocess.run([CUE, *args], cwd=ROOT, capture_output=True, text=True, timeout=15)
    executable = shutil.which(CUE)
    if executable is None:
        raise ValueError("CUE executable unavailable")
    env = dict(os.environ, CUE_REGISTRY="none", CUE_CACHE_DIR=str(WORKSPACE / ".cue-cache"),
               CUE_CONFIG_DIR=str(WORKSPACE / ".cue-config"))
    env.pop("CUE_DEBUG", None)
    env.pop("CUE_EXPERIMENT", None)
    return subprocess.run([str(Path(executable).resolve()), *args], cwd=WORKSPACE,
                          env=env, capture_output=True, text=True, timeout=15)

def checked_json(*args):
    result = run(*args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "CUE evaluation failed")
    return json.loads(result.stdout)

def registry():
    entries = checked_json("export", REGISTRY, "-e", "registry")
    if WORKSPACE is not None:
        validate_workspace_registry(entries)
    return entries

def project_file(relative, directory):
    root = WORKSPACE if WORKSPACE is not None else ROOT
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root / directory) or not path.is_file():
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
    return checked_json("export", str(ROOT / "analysis/classification.cue"), str(request), "-e", "report")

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

def comparison_control(entry, old, new):
    """Use an explicit shared version-specific control when needed.

    A conflicting pair of declared controls is not silently resolved by
    direction. The selected witness must still pass both native schemas.
    """
    controls={entry["versions"][v]["control"] for v in (old,new)
              if "control" in entry["versions"][v]}
    if len(controls)>1:
        raise ValueError("Versions declare conflicting reference controls")
    return next(iter(controls)) if controls else entry["control"]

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
    control = project_file(comparison_control(entry, old, new), "examples")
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
        return checked_json("export", str(ROOT / "analysis/policy.cue"), str(request), "-e", "result")

def receipt_sources(comparison, has_policy):
    """Bind the model, witness generator, control and evaluator by exact bytes."""
    entry = registry()[comparison["contract"]]
    tool_files = [ROOT / "analysis/classification.cue", ROOT / "scripts/analyze.py"]
    if has_policy:
        tool_files.append(ROOT / "analysis/policy.cue")
    base = WORKSPACE if WORKSPACE is not None else ROOT
    model_files = [base / REGISTRY, project_file(entry["schemaFile"], "contracts"),
                   project_file(entry["domainFile"], "analysis"),
                   project_file(comparison_control(entry, comparison["from"], comparison["to"]), "examples")]
    result = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in tool_files}
    prefix = "workspace/" if WORKSPACE is not None else ""
    result.update({prefix + path.relative_to(base).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in model_files})
    return result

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
    parser.add_argument("--workspace", type=Path, help="trusted local contract workspace")
    parser.add_argument("--policy", type=Path, help="JSON compatibility gate; exit 3 on policy denial")
    parser.add_argument("--verify-report", type=Path, help="replay a saved report against the local CUE source")
    parser.add_argument("--expected-sha256", help="independent expected digest for --verify-report")
    args = parser.parse_args()
    try:
        with workspace_scope(args.workspace):
            report, status = execute(args)
        print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
        return status
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2


def execute(args):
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
        return report, 3 if report["policyPassed"] is False else 0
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
    return report, 3 if args.policy and not report["policy"]["passed"] else 0

if __name__ == "__main__":
    sys.exit(main())
