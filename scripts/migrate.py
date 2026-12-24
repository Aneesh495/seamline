"""Apply an explicit CUE-defined migration and independently validate its output."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import canonical, checked_json, coordinate, load_unique_json, project_file, registry, validation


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
    return [] if before == after else [{"field": prefix, "before": before, "after": after}]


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
    if not isinstance(source, dict) or not isinstance(intent, dict):
        raise ValueError("source and intent must be JSON objects")
    entry = entries[contract]
    spec = entry["migration"]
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


def read_input(path, label):
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"{label} must be a regular JSON file no larger than 1 MiB")
    return load_unique_json(path, label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--changes", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = migrate(args.contract, read_input(args.input, "input"),
                         read_input(args.changes, "intent"))
    except (OSError, ValueError, RuntimeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0 if report["targetAccepted"] else 3


if __name__ == "__main__":
    sys.exit(main())
