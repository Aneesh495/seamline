"""Native deterministic budgeted dependency rollout planning and replay."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import ROOT, canonical, checked_json, cue_version, sha256_json
from batch import load_bounded,MAX_REPORT

MODEL=ROOT/"analysis/rollout-graph.cue"
MAX_GRAPH=65536


def evaluate_graph(request):
    if not isinstance(request,dict) or len(canonical(request).encode())>MAX_GRAPH:
        raise ValueError("Invalid or oversized rollout graph")
    with TemporaryDirectory(prefix="seamline-rollout-graph-") as directory:
        source=Path(directory)/"graph.json"
        source.write_text(canonical({"request":request})+"\n")
        # Export the input itself first: a partially evaluated result can omit
        # an incomplete required field when a CUE comprehension does not select it.
        # The native schema, not a Python copy of its constraints, validates it.
        validated=checked_json("export",str(MODEL),str(source),"-e","request")
        if canonical(validated)!=canonical(request):
            raise RuntimeError("Native rollout graph changed explicit request")
        return checked_json("export",str(MODEL),str(source),"-e","result")


def context():
    paths=(MODEL,ROOT/"scripts/rollout.py",ROOT/"scripts/analyze.py",ROOT/"scripts/batch.py")
    return {"format":"seamline-rollout-plan-receipt-v1","cueVersion":cue_version(),
            "sourceFiles":{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def seal_graph(request):
    before=context()
    plan=evaluate_graph(request)
    if context()!=before:raise RuntimeError("Rollout planner source changed during evaluation")
    report={"format":"seamline-rollout-plan-v1","request":request,"plan":plan,"receipt":before}
    before["reportSHA256"]=sha256_json(report)
    return report


def verify_graph(report,expected=None):
    if not isinstance(report,dict) or set(report)!={"format","request","plan","receipt"} or report["format"]!="seamline-rollout-plan-v1":
        raise ValueError("Unknown rollout plan report")
    receipt=report["receipt"]
    if not isinstance(receipt,dict) or set(receipt)!={"format","cueVersion","sourceFiles","reportSHA256"}:
        raise ValueError("Unknown rollout plan receipt")
    digest=receipt["reportSHA256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("Invalid rollout plan digest")
    unsigned=report|{"receipt":{k:v for k,v in receipt.items() if k!="reportSHA256"}}
    if sha256_json(unsigned)!=digest or (expected is not None and digest!=expected):
        raise ValueError("Rollout plan digest mismatch")
    rebuilt=seal_graph(report["request"])
    if canonical(rebuilt)!=canonical(report):raise ValueError("Rollout plan differs from native replay")
    return {"verified":True,"reportSHA256":digest,"status":rebuilt["plan"]["status"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("request",type=Path,nargs="?")
    parser.add_argument("--verify-report",type=Path)
    parser.add_argument("--expected-sha256")
    args=parser.parse_args()
    try:
        if args.verify_report:
            if args.request is not None:raise ValueError("Verification uses the saved graph")
            result=verify_graph(load_bounded(args.verify_report,MAX_REPORT),args.expected_sha256)
            status=result["status"]
        else:
            if args.request is None or args.expected_sha256 is not None:
                raise ValueError("Rollout planner needs a graph request")
            result=seal_graph(load_bounded(args.request,MAX_GRAPH))
            status=result["plan"]["status"]
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,RecursionError,subprocess.TimeoutExpired) as error:
        print(f"seamline: {error}",file=sys.stderr);return 2
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    return 0 if status=="ready" else 3


if __name__=="__main__":
    sys.exit(main())
