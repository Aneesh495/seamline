"""Native wave-gated document migration; no caller files are ever modified."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import ROOT, canonical, checked_json, cue_version, sha256_json
from batch import load_bounded, MAX_REPORT
from chain import plan, context, seal_chain
from rollout import MODEL as GRAPH, MAX_GRAPH

MANIFEST=ROOT/"analysis/rollout-migration.cue"
GATE=ROOT/"analysis/rollout-gate.cue"


def native_plan(manifest):
    if not isinstance(manifest,dict) or len(canonical(manifest).encode())>MAX_GRAPH:
        raise ValueError("Invalid or oversized rollout migration manifest")
    with TemporaryDirectory(prefix="seamline-rollout-migration-") as directory:
        p=Path(directory)/"manifest.json"
        p.write_text(canonical({"manifest":manifest})+"\n")
        files=(str(MANIFEST),str(GRAPH),str(p))
        validated=checked_json("export",*files,"-e","manifest")
        if canonical(validated)!=canonical(manifest):
            raise RuntimeError("Native rollout changed explicit manifest")
        # Require the derived native request to be fully concrete before using
        # its result, including all explicit v4 estimates and capacity bounds.
        checked_json("export",*files,"-e","request")
        return checked_json("export",*files,"-e","result"), checked_json("export",*files,"-e","requirements")


def native_gate(graph,waves,requirements=None,policy=None):
    results=[[{"name":d["name"],
               **{k:d["report"][k] for k in ("targetAccepted","output","failedStep")},
               "edits":[c["field"] for step in d["report"]["steps"] for c in step["changes"]]}
              for d in w] for w in waves]
    with TemporaryDirectory(prefix="seamline-rollout-gate-") as directory:
        p=Path(directory)/"results.json"
        p.write_text(canonical({"plan":graph,"waves":results,"requirements":requirements or [],"policy":policy})+"\n")
        return checked_json("export",str(GATE),str(p),"-e","gate")


def fingerprints(documents):
    out={}
    for d in documents:
        _,_,entry,selected=plan(d["contract"],d["from"],d["to"],d["intents"])
        out[d["name"]]=context(entry,selected)
    return out


def own_context():
    paths=(MANIFEST,GATE,GRAPH,ROOT/"scripts/rollout_migration.py",ROOT/"scripts/rollout.py",
           ROOT/"scripts/batch.py",ROOT/"scripts/analyze.py")
    return {"cueVersion":cue_version(),"sourceFiles":{p.relative_to(ROOT).as_posix():
            hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def seal_rollout(manifest):
    before=own_context()
    graph,requirements=native_plan(manifest)
    waves=[]
    gate=native_gate(graph,waves,requirements,manifest.get("policy"))
    if gate["decision"]=="in-progress":
        documents={d["name"]:d for d in manifest["documents"]}
        contexts=fingerprints(manifest["documents"])
        for wave in graph["waves"]:
            results=[]
            for name in wave["documents"]:
                d=documents[name]
                report=seal_chain(d["contract"],d["from"],d["to"],d["source"],d["intents"])
                if {k:v for k,v in report["receipt"].items() if k!="reportSHA256"}!=contexts[name]:
                    raise RuntimeError("Migration route changed during rollout")
                # Full chain receipts remain evidence; only gate.outputs are deployable proposals.
                results.append({"name":name,"report":report})
            waves.append(results)
            gate=native_gate(graph,waves,requirements,manifest.get("policy"))
            if gate["decision"]!="in-progress":break
        if fingerprints(manifest["documents"])!=contexts:
            raise RuntimeError("Migration route source changed during rollout")
    if own_context()!=before:raise RuntimeError("Rollout source changed during evaluation")
    receipt={"format":"seamline-rollout-migration-receipt-v1",**before}
    report={"format":"seamline-rollout-migration-report-v1","manifest":manifest,
            "plan":graph,"waves":waves,"gate":gate,"receipt":receipt}
    receipt["reportSHA256"]=sha256_json(report)
    if len(canonical(report).encode())>MAX_REPORT:raise ValueError("Rollout report exceeds verification limit")
    return report


def verify_rollout(report,expected=None):
    if not isinstance(report,dict) or report.get("format")!="seamline-rollout-migration-report-v1":
        raise ValueError("Unknown rollout migration report")
    receipt=report.get("receipt")
    if not isinstance(receipt,dict) or set(receipt)!={"format","cueVersion","sourceFiles","reportSHA256"}:
        raise ValueError("Unknown rollout migration receipt")
    digest=receipt["reportSHA256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("Invalid rollout migration digest")
    unsigned=report|{"receipt":{k:v for k,v in receipt.items() if k!="reportSHA256"}}
    if sha256_json(unsigned)!=digest or (expected is not None and digest!=expected):
        raise ValueError("Rollout migration digest mismatch")
    rebuilt=seal_rollout(report.get("manifest"))
    if canonical(rebuilt)!=canonical(report):raise ValueError("Rollout migration differs from exact native replay")
    return {"verified":True,"reportSHA256":digest,"decision":rebuilt["gate"]["decision"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("manifest",type=Path,nargs="?")
    parser.add_argument("--verify-report",type=Path)
    parser.add_argument("--expected-sha256")
    args=parser.parse_args()
    try:
        if args.verify_report:
            if args.manifest is not None:raise ValueError("Verification uses the saved manifest")
            report=verify_rollout(load_bounded(args.verify_report,MAX_REPORT),args.expected_sha256)
            decision=report["decision"]
        else:
            if args.manifest is None or args.expected_sha256 is not None:raise ValueError("Rollout needs a manifest")
            report=seal_rollout(load_bounded(args.manifest,MAX_GRAPH))
            decision=report["gate"]["decision"]
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,RecursionError,subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}",file=sys.stderr);return 2
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    return 0 if decision=="allowed" else 3


if __name__=="__main__":
    sys.exit(main())
