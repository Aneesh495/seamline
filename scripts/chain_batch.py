"""Native atomic document-batch migration gate and exact receipt replay."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import ROOT,canonical,checked_json,cue_version,sha256_json
from batch import load_bounded,MAX_MANIFEST,MAX_REPORT
from chain import plan,context,seal_chain

MODEL=ROOT/"analysis/chain-batch.cue"


def native_manifest(manifest):
    if not isinstance(manifest,dict) or len(canonical(manifest).encode())>MAX_MANIFEST:
        raise ValueError("Invalid or oversized chain batch manifest")
    with TemporaryDirectory(prefix="seamline-chain-batch-manifest-") as directory:
        p=Path(directory)/"manifest.json"
        p.write_text(canonical({"manifest":manifest})+"\n")
        validated=checked_json("export",str(MODEL),str(p),"-e","manifest")
    if canonical(validated)!=canonical(manifest):
        raise RuntimeError("Native manifest changed the explicit input")
    return validated


def preflight(manifest):
    # Resolve all native paths and exact edge alignment before undertaking
    # any transformation. The operation never writes caller documents.
    fingerprints={}
    for document in manifest["documents"]:
        _,_,entry,selected=plan(document["contract"],document["from"],document["to"],document["intents"])
        fingerprints[document["name"]]=context(entry,selected)
    return fingerprints


def own_context():
    paths=(MODEL,ROOT/"scripts/chain_batch.py",ROOT/"scripts/batch.py")
    return {"cueVersion":cue_version(),"sourceFiles":{p.relative_to(ROOT).as_posix():
            hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}


def native_gate(manifest,documents):
    results=[{"name":d["name"],**{k:d["report"][k] for k in ("targetAccepted","output","failedStep")}} for d in documents]
    with TemporaryDirectory(prefix="seamline-chain-batch-gate-") as directory:
        p=Path(directory)/"results.json"
        p.write_text(canonical({"manifest":manifest,"results":results})+"\n")
        return checked_json("export",str(MODEL),str(p),"-e","gate")


def seal_chain_batch(manifest):
    manifest=native_manifest(manifest)
    own=own_context()
    before=preflight(manifest)
    documents=[]
    for document in manifest["documents"]:
        result=seal_chain(document["contract"],document["from"],document["to"],document["source"],document["intents"])
        # Compare the actual exact chain context, not only a document name.
        actual={k:v for k,v in result["receipt"].items() if k!="reportSHA256"}
        if actual!=before[document["name"]]:
            raise RuntimeError("Chain source or runtime changed during batch")
        documents.append({"name":document["name"],"report":result})
    gate=native_gate(manifest,documents)
    if own_context()!=own or preflight(manifest)!=before:
        raise RuntimeError("Batch source or runtime changed during evaluation")
    receipt={"format":"seamline-chain-batch-receipt-v1",**own,
             "manifestSHA256":sha256_json(manifest)}
    report={"format":"seamline-chain-batch-report-v1","manifest":manifest,
            "documents":documents,"gate":gate,"receipt":receipt}
    receipt["reportSHA256"]=sha256_json(report)
    if len(canonical(report).encode())>MAX_REPORT:
        raise ValueError("Chain batch report exceeds verification limit")
    return report


def verify_chain_batch(report,expected=None):
    if not isinstance(report,dict) or report.get("format")!="seamline-chain-batch-report-v1":
        raise ValueError("Unknown chain batch report")
    receipt=report.get("receipt")
    if not isinstance(receipt,dict) or set(receipt)!={"format","cueVersion","sourceFiles","manifestSHA256","reportSHA256"}:
        raise ValueError("Unknown chain batch receipt")
    digest=receipt["reportSHA256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("Invalid chain batch digest")
    unsigned=report|{"receipt":{k:v for k,v in receipt.items() if k!="reportSHA256"}}
    if sha256_json(unsigned)!=digest or (expected is not None and digest!=expected):
        raise ValueError("Chain batch digest mismatch")
    rebuilt=seal_chain_batch(report.get("manifest"))
    if canonical(rebuilt)!=canonical(report):
        raise ValueError("Chain batch differs from exact native replay")
    return {"verified":True,"reportSHA256":digest,"decision":rebuilt["gate"]["decision"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("manifest",type=Path,nargs="?")
    parser.add_argument("--verify-report",type=Path)
    parser.add_argument("--expected-sha256")
    args=parser.parse_args()
    try:
        if args.verify_report:
            if args.manifest is not None:
                raise ValueError("Verification uses the saved manifest")
            if args.expected_sha256 is not None and not re.fullmatch("[0-9a-f]{64}",args.expected_sha256):
                raise ValueError("Invalid expected digest")
            report=verify_chain_batch(load_bounded(args.verify_report,MAX_REPORT),args.expected_sha256)
            denied=report["decision"]=="denied"
        else:
            if args.manifest is None or args.expected_sha256 is not None:
                raise ValueError("Chain batch needs a manifest")
            report=seal_chain_batch(load_bounded(args.manifest,MAX_MANIFEST))
            denied=report["gate"]["decision"]=="denied"
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,RecursionError,subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    return 3 if denied else 0


if __name__=="__main__":
    sys.exit(main())
