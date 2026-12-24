"""Evaluate named compatibility comparisons and replay the complete decision artifact."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from analyze import (analyze, canonical, cue_version, evaluate_policy, registry,
                     receipt_sources, seal_report, sha256_json, workspace_scope)

FORMAT = "seamline-batch-v1"
REPORT_FORMAT = "seamline-batch-report-v1"
MAX_MANIFEST = 1024 * 1024
MAX_REPORT = 64 * 1024 * 1024


def load_bounded(path, limit):
    # Open nonblocking then validate the open descriptor: a replaced FIFO
    # cannot turn a CI gate into an unbounded read.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Batch input must be a regular file")
        if info.st_size > limit:
            raise ValueError("Batch input exceeds byte limit")
        raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Batch input exceeds byte limit")

    def unique(fields):
        result = {}
        for key, value in fields:
            if key in result:
                raise ValueError(f"duplicate JSON field: {key}")
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError(f"nonfinite JSON number: {value}")

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=nonfinite)
    # Also reject exponent overflow parsed by json.loads as infinity.
    canonical(value)
    return value


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {"format", "comparisons"} or manifest["format"] != FORMAT:
        raise ValueError("Expected a seamline-batch-v1 manifest")
    if len(canonical(manifest).encode("utf-8")) > MAX_MANIFEST:
        raise ValueError("Batch manifest exceeds verification limit")
    items = manifest["comparisons"]
    if not isinstance(items, list) or not 1 <= len(items) <= 8:
        raise ValueError("Batch requires one to eight comparisons")
    contracts = registry()
    names = set()
    for item in items:
        if not isinstance(item, dict) or set(item) not in (
                {"name", "contract", "from", "to"}, {"name", "contract", "from", "to", "policy"}):
            raise ValueError("Invalid comparison fields")
        name = item["name"]
        if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9-]{0,63}", name) or name in names:
            raise ValueError("Comparison names must be unique lowercase identifiers")
        names.add(name)
        if not all(isinstance(item[key], str) for key in ("contract", "from", "to")):
            raise ValueError("Contract and version selectors must be strings")
        contract = contracts.get(item["contract"])
        if contract is None or any(item[key] not in contract["versions"] for key in ("from", "to")):
            raise ValueError(f"Unknown registered comparison: {name}")
        if "policy" in item and not isinstance(item["policy"], dict):
            raise ValueError("Explicit policy must be a JSON object")
    return items


def build_batch(manifest, jobs):
    items = validate_manifest(manifest)
    runtime_before = cue_version()
    evaluator_before = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    bound_sources = {}
    for item in items:
        pair = item["contract"], item["from"], item["to"]
        identity = (*pair, "policy" in item)
        if identity not in bound_sources:
            comparison = {"contract": pair[0], "from": pair[1], "to": pair[2]}
            bound_sources[identity] = receipt_sources(comparison, identity[-1])
    cache = {}
    results = []
    counts = {"allowed": 0, "denied": 0, "unassessed": 0}
    for item in items:
        pair = item["contract"], item["from"], item["to"]
        if pair not in cache:
            cache[pair] = analyze(jobs, *pair)
        single = dict(cache[pair])
        policy = item.get("policy")
        if policy is None:
            status = "unassessed"
        else:
            single["policy"] = evaluate_policy(single, policy)
            status = "allowed" if single["policy"]["passed"] else "denied"
        counts[status] += 1
        sealed = seal_report(single, policy)
        if sealed["receipt"]["sourceFiles"] != bound_sources[(*pair, policy is not None)]:
            raise ValueError("Comparison sources changed during batch evaluation")
        if sealed["receipt"]["cueVersion"] != runtime_before:
            raise ValueError("CUE runtime changed during batch evaluation")
        results.append({"name": item["name"], "decision": status, "report": sealed})
    for identity, fingerprints in bound_sources.items():
        comparison = {"contract": identity[0], "from": identity[1], "to": identity[2]}
        if receipt_sources(comparison, identity[-1]) != fingerprints:
            raise ValueError("Comparison sources changed during batch evaluation")
    if cue_version() != runtime_before or hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != evaluator_before:
        raise ValueError("Batch evaluator or CUE runtime changed during evaluation")
    decision = "denied" if counts["denied"] else "unassessed" if counts["unassessed"] else "allowed"
    report = {"format": REPORT_FORMAT, "scope": "declared-finite-witness-corpora",
              "manifest": manifest, "results": results, "counts": counts, "decision": decision,
              "policyPassed": None if decision == "unassessed" else decision == "allowed"}
    report["receipt"] = {"cueVersion": runtime_before, "manifestSHA256": sha256_json(manifest),
                         "evaluatorSHA256": evaluator_before}
    report["receipt"]["batchSHA256"] = sha256_json(report)
    if len(canonical(report).encode("utf-8")) > MAX_REPORT:
        raise ValueError("Batch report exceeds verification limit")
    return report


def verify_batch(report, jobs, expected=None):
    if not isinstance(report, dict) or report.get("format") != REPORT_FORMAT:
        raise ValueError("Invalid batch report")
    receipt = report.get("receipt")
    if not isinstance(receipt, dict) or set(receipt) != {
            "cueVersion", "manifestSHA256", "evaluatorSHA256", "batchSHA256"}:
        raise ValueError("Unknown or incomplete batch receipt")
    digest = receipt["batchSHA256"]
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid batch digest")
    unsigned = dict(report, receipt={k: v for k, v in receipt.items() if k != "batchSHA256"})
    if sha256_json(unsigned) != digest:
        raise ValueError("Batch digest mismatch")
    if expected is not None and digest != expected:
        raise ValueError("Batch differs from independently supplied digest")
    manifest = report.get("manifest")
    if sha256_json(manifest) != receipt["manifestSHA256"]:
        raise ValueError("Manifest fingerprint mismatch")
    if (receipt["evaluatorSHA256"] != hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            or receipt["cueVersion"] != cue_version()):
        raise ValueError("Batch evaluator or CUE runtime fingerprint mismatch")
    rebuilt = build_batch(manifest, jobs)
    if canonical(rebuilt) != canonical(report):
        raise ValueError("Batch report differs from full native CUE replay")
    return {"verified": True, "batchSHA256": digest, "decision": rebuilt["decision"],
            "counts": rebuilt["counts"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("manifest", nargs="?", type=Path)
    parser.add_argument("--verify-report", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--workspace", type=Path, help="trusted local contract workspace")
    args = parser.parse_args(argv)
    try:
        if (args.manifest is None) == (args.verify_report is None):
            raise ValueError("Provide exactly one manifest or receipt")
        if args.expected_sha256 is not None:
            if args.verify_report is None or not re.fullmatch("[0-9a-f]{64}", args.expected_sha256):
                raise ValueError("expected-sha256 requires a receipt and 64 lowercase hex digits")
        with workspace_scope(args.workspace):
            if args.verify_report is not None:
                report = verify_batch(load_bounded(args.verify_report, MAX_REPORT), args.jobs, args.expected_sha256)
            else:
                report = build_batch(load_bounded(args.manifest, MAX_MANIFEST), args.jobs)
        # Emit exactly one canonical document (including newline), within the
        # same size limit the verifier accepts.
        output = canonical(report) + "\n"
        if len(output.encode("utf-8")) > MAX_REPORT:
            raise ValueError("Batch report exceeds verification limit")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}", file=sys.stderr)
        return 2
    print(output, end="")
    return 3 if report["decision"] == "denied" else 0


if __name__ == "__main__":
    sys.exit(main())
