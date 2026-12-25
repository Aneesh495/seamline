"""Apply an explicit CUE-defined migration and independently validate its output."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import (REGISTRY, ROOT, canonical, checked_json, coordinate, cue_version,
                     load_unique_json, project_file, registry, sha256_json, validation)


def field_changes(before, after, prefix=""):
    """Independently enumerate changes; migration may not add or remove fields."""
    if isinstance(before, dict) and isinstance(after, dict):
        if set(before) != set(after):
            raise RuntimeError("Migration added or removed a field")
        changes = []
        for key in sorted(before):
            field = f"{prefix}.{key}" if prefix else key
            changes.extend(field_changes(before[key], after[key], field))
        return changes
    if type(before) is not type(after):
        raise RuntimeError("Migration changed a field type")
    return [] if canonical(before) == canonical(after) else [{"field": prefix, "before": before, "after": after}]


def verify_intent(source, output, intent, paths):
    """Enforce the declared operator consent independently of the transformation."""
    if len(set(paths.values())) != len(paths) or not set(intent) <= set(paths):
        raise ValueError("Unknown or ambiguous migration intent")
    requested = {paths[key]: value for key, value in intent.items() if value is not None}
    changes = field_changes(source, output)
    for change in changes:
        field = change["field"]
        if field not in requested or canonical(requested[field]) != canonical(change["after"]):
            raise RuntimeError(f"Migration changed unapproved field: {field}")
    for field, value in requested.items():
        if coordinate(output, field) != canonical(value):
            raise RuntimeError(f"Migration did not apply requested field: {field}")
    return changes


def migrate(contract, source, intent):
    entries = registry()
    if contract not in entries or "migration" not in entries[contract]:
        raise ValueError(f"no registered migration for {contract}")
    entry = entries[contract]
    return migrate_step(contract, entry, entry["migration"], source, intent)


def migrate_step(contract, entry, spec, source, intent):
    """Execute one selected native edge, with independent explicit-intent checks."""
    if not isinstance(source, dict) or not isinstance(intent, dict):
        raise ValueError("source and intent must be JSON objects")
    schema = project_file(entry["schemaFile"], "contracts")
    transformer = project_file(spec["file"], "migrations")
    old, new = (entry["versions"][spec[direction]]["definition"] for direction in ("from", "to"))
    with TemporaryDirectory(prefix="seamline-migration-") as directory:
        folder = Path(directory)
        input_path = folder / "input.json"
        input_path.write_text(canonical(source) + "\n")
        old_errors = validation(old, input_path, schema)
        if old_errors:
            raise ValueError(f"source violates {spec['from']}: {canonical(old_errors)}")
        request = folder / "request.json"
        request.write_text(canonical({"request": {"input": source, "intent": intent}}) + "\n")
        result = checked_json("export", str(schema), str(transformer), str(request), "-e", "result")
        if (not isinstance(result, dict) or set(result) != {"output", "changes"}
                or not isinstance(result["output"], dict) or not isinstance(result["changes"], list)):
            raise RuntimeError("Invalid CUE migration result shape")
        if any(not isinstance(row, dict) or set(row) != {"field", "before", "after"}
               or not isinstance(row["field"], str) for row in result["changes"]):
            raise RuntimeError("Invalid CUE migration change record")
        expected = verify_intent(source, result["output"], intent, spec["intentPaths"])
        if canonical(sorted(result["changes"], key=lambda row: row["field"])) != canonical(expected):
            raise RuntimeError("CUE migration change list disagrees with independent field diff")
        output_path = folder / "output.json"
        output_path.write_text(canonical(result["output"]) + "\n")
        target_errors = validation(new, output_path, schema)
    return {"format": "seamline-migration-v1",
            "comparison": {"contract": contract, "from": spec["from"], "to": spec["to"]},
            "input": source, "intent": intent, **result, "targetAccepted": not target_errors,
            "targetRejections": target_errors}


def migration_sources(contract):
    """Bind the exact registry, schemas, transformation and both evaluator sources."""
    entries = registry()
    if contract not in entries or "migration" not in entries[contract]:
        raise ValueError(f"no registered migration for {contract}")
    entry = entries[contract]
    paths = [ROOT / REGISTRY, ROOT / "scripts/analyze.py", ROOT / "scripts/migrate.py",
             project_file(entry["schemaFile"], "contracts"),
             project_file(entry["migration"]["file"], "migrations")]
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}


def receipt_context(contract):
    return {"format": "seamline-migration-report-v1", "cueVersion": cue_version(),
            "sourceFiles": migration_sources(contract)}


def seal_migration(contract, source, intent):
    """Evaluate then bind an exact candidate, rejecting source/runtime drift."""
    context = receipt_context(contract)
    report = migrate(contract, source, intent)
    if receipt_context(contract) != context:
        raise RuntimeError("Migration source or runtime changed during evaluation")
    sealed = {**report, "receipt": context}
    context["reportSHA256"] = sha256_json(sealed)
    return sealed


def verify_migration(report, expected_sha256=None):
    """Verify content identity and replay source, explicit intent and target verdict.

    Checksums are not signatures. A rehashed claim is compared against the
    independently re-executed native transformation and field consent checks.
    """
    fields = {"format", "comparison", "input", "intent", "output", "changes",
              "targetAccepted", "targetRejections", "receipt"}
    if not isinstance(report, dict) or set(report) != fields:
        raise ValueError("Unknown or incomplete migration report fields")
    if report["format"] != "seamline-migration-v1":
        raise ValueError("Unsupported migration report format")
    receipt = report["receipt"]
    if not isinstance(receipt, dict) or set(receipt) != {
            "format", "cueVersion", "sourceFiles", "reportSHA256"}:
        raise ValueError("Unknown or incomplete migration receipt fields")
    if receipt["format"] != "seamline-migration-report-v1":
        raise ValueError("Unsupported migration receipt format")
    digest = receipt["reportSHA256"]
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid report digest")
    unsigned = {**report, "receipt": {key: value for key, value in receipt.items()
                                      if key != "reportSHA256"}}
    if sha256_json(unsigned) != digest:
        raise ValueError("Report digest mismatch")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Report differs from independently supplied digest")
    comparison = report["comparison"]
    if (not isinstance(comparison, dict) or set(comparison) != {"contract", "from", "to"}
            or not all(isinstance(value, str) for value in comparison.values())):
        raise ValueError("Invalid migration comparison")
    contract = comparison["contract"]
    context = receipt_context(contract)
    if receipt["sourceFiles"] != context["sourceFiles"]:
        raise ValueError("Source fingerprint mismatch")
    if receipt["cueVersion"] != context["cueVersion"]:
        raise ValueError("CUE runtime version mismatch")
    rebuilt = seal_migration(contract, report["input"], report["intent"])
    if canonical(rebuilt) != canonical(report):
        raise ValueError("Migration report differs from native CUE replay")
    return {"verified": True, "reportSHA256": digest, "comparison": rebuilt["comparison"],
            "targetAccepted": rebuilt["targetAccepted"]}


def read_input(path, label, max_mib=1):
    if not path.is_file() or path.stat().st_size > max_mib * 1024 * 1024:
        raise ValueError(f"{label} must be a regular JSON file no larger than {max_mib} MiB")
    return load_unique_json(path, label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract")
    parser.add_argument("--input", type=Path)
    parser.add_argument("--changes", type=Path)
    parser.add_argument("--verify-report", type=Path,
                        help="replay a saved migration candidate with the same local sources")
    parser.add_argument("--expected-sha256", help="independent expected digest for --verify-report")
    args = parser.parse_args()
    try:
        if args.verify_report is not None:
            if any(value is not None for value in (args.contract, args.input, args.changes)):
                raise ValueError("verify-report uses the source and intent from the saved report")
            if (args.expected_sha256 is not None
                    and not re.fullmatch("[0-9a-f]{64}", args.expected_sha256)):
                raise ValueError("expected-sha256 must contain 64 lowercase hex digits")
            report = verify_migration(read_input(args.verify_report, "report", max_mib=8),
                                      args.expected_sha256)
        else:
            if args.expected_sha256 is not None:
                raise ValueError("expected-sha256 requires verify-report")
            if any(value is None for value in (args.contract, args.input, args.changes)):
                raise ValueError("migration requires --contract, --input and --changes")
            report = seal_migration(args.contract, read_input(args.input, "input"),
                                    read_input(args.changes, "intent"))
    except (OSError, ValueError, RuntimeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0 if report["targetAccepted"] else 3


if __name__ == "__main__":
    sys.exit(main())
