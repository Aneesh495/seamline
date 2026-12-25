"""Orchestrate a unique native migration route, seal and replay all stages."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import (ROOT, REGISTRY, canonical, checked_json, cue_version, project_file,
                     registry, sha256_json, validation)
from migrate import migrate_step, read_input
from routes import registered_route, migration_edges


def plan(contract,start,end,intents):
    route=registered_route(contract,start,end)
    if route["status"]!="unique":
        raise ValueError(f"Migration route is {route['status']}")
    path=route["route"]
    if not isinstance(intents,list) or len(canonical(intents).encode())>1048576:
        raise ValueError("Invalid or oversized route intent list")
    with TemporaryDirectory(prefix="seamline-chain-intent-") as directory:
        request=Path(directory)/"request.json"
        request.write_text(canonical({"request":{"route":path,"intents":intents}})+"\n")
        ordered=checked_json("export",str(ROOT/"analysis/chain-intents.cue"),str(request),"-e","result")
    if canonical(ordered)!=canonical(intents):
        raise RuntimeError("Native intent alignment changed the explicit input")
    entry=registry()[contract]
    by_edge={(e["from"],e["to"]):e for e in migration_edges(entry)}
    selected=[by_edge[(a,b)] for a,b in zip(path,path[1:])]
    return path,ordered,entry,selected


def context(entry,selected):
    paths=[ROOT/name for name in (REGISTRY,"analysis/routes.cue","analysis/chain-intents.cue",
           "scripts/analyze.py","scripts/migrate.py","scripts/routes.py","scripts/chain.py")]
    paths.append(project_file(entry["schemaFile"],"contracts"))
    paths.extend(project_file(e["file"],"migrations") for e in selected)
    return {"format":"seamline-chain-receipt-v1","cueVersion":cue_version(),
            "sourceFiles":{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in paths}}


def seal_chain(contract,start,end,source,intents):
    if not isinstance(source,dict):
        raise ValueError("Chain source must be a JSON object")
    path,ordered,entry,selected=plan(contract,start,end,intents)
    bound=context(entry,selected)
    steps=[]
    candidate=source
    failed=None
    # Even an identity route requires a source satisfying the declared version.
    if not selected:
        with TemporaryDirectory(prefix="seamline-identity-") as directory:
            p=Path(directory)/"source.json";p.write_text(canonical(source)+"\n")
            errors=validation(entry["versions"][start]["definition"],p,project_file(entry["schemaFile"],"contracts"))
            if errors:raise ValueError(f"source violates {start}: {canonical(errors)}")
    for index,(spec,step) in enumerate(zip(selected,ordered,strict=True),1):
        result=migrate_step(contract,entry,spec,candidate,step["intent"])
        steps.append(result)
        if not result["targetAccepted"]:
            # No subsequent transformation or final target candidate is exposed.
            failed=index
            break
        candidate=result["output"]
    # Re-read the native registry and route to detect midflight changes,
    # then rebind the exact schema and selected transformer/model sources.
    new_path,new_intents,new_entry,new_selected=plan(contract,start,end,intents)
    if (new_path!=path or canonical(new_intents)!=canonical(ordered)
            or canonical(new_entry)!=canonical(entry) or canonical(new_selected)!=canonical(selected)
            or context(new_entry,new_selected)!=bound):
        raise RuntimeError("Chain source, route or runtime changed during evaluation")
    report={"format":"seamline-chain-v1","comparison":{"contract":contract,"from":start,"to":end},
            "route":path,"input":source,"intents":intents,"steps":steps,
            "output":candidate if failed is None else None,"targetAccepted":failed is None,
            "failedStep":failed,"receipt":bound}
    bound["reportSHA256"]=sha256_json(report)
    return report


def verify_chain(report,expected=None):
    fields={"format","comparison","route","input","intents","steps","output","targetAccepted","failedStep","receipt"}
    if not isinstance(report,dict) or set(report)!=fields or report["format"]!="seamline-chain-v1":
        raise ValueError("Unknown or incomplete chain report")
    receipt=report["receipt"]
    if not isinstance(receipt,dict) or set(receipt)!={"format","cueVersion","sourceFiles","reportSHA256"}:
        raise ValueError("Unknown or incomplete chain receipt")
    digest=receipt["reportSHA256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("Invalid chain digest")
    unsigned={**report,"receipt":{k:v for k,v in receipt.items() if k!="reportSHA256"}}
    if sha256_json(unsigned)!=digest or (expected is not None and expected!=digest):
        raise ValueError("Chain report digest mismatch")
    comp=report["comparison"]
    if (not isinstance(comp,dict) or set(comp)!={"contract","from","to"}
            or not all(isinstance(x,str) for x in comp.values())):
        raise ValueError("Invalid chain comparison")
    rebuilt=seal_chain(comp["contract"],comp["from"],comp["to"],report["input"],report["intents"])
    if canonical(rebuilt)!=canonical(report):
        raise ValueError("Chain report differs from native replay")
    return {"verified":True,"reportSHA256":digest,"targetAccepted":rebuilt["targetAccepted"],
            "failedStep":rebuilt["failedStep"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--contract")
    parser.add_argument("--from",dest="start")
    parser.add_argument("--to",dest="end")
    parser.add_argument("--input",type=Path)
    parser.add_argument("--intents",type=Path)
    parser.add_argument("--verify-report",type=Path)
    parser.add_argument("--expected-sha256")
    args=parser.parse_args()
    inputs=(args.contract,args.start,args.end,args.input,args.intents)
    try:
        if args.verify_report is not None:
            if any(x is not None for x in inputs):raise ValueError("verify-report uses saved chain inputs")
            if args.expected_sha256 is not None and not re.fullmatch("[0-9a-f]{64}",args.expected_sha256):
                raise ValueError("Invalid expected digest")
            report=verify_chain(read_input(args.verify_report,"report",max_mib=8),args.expected_sha256)
        else:
            if any(x is None for x in inputs) or args.expected_sha256 is not None:
                raise ValueError("Chain needs contract, from, to, input and intents")
            report=seal_chain(args.contract,args.start,args.end,read_input(args.input,"input"),read_input(args.intents,"intents"))
    except (OSError,ValueError,RuntimeError,RecursionError,subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    return 0 if report["targetAccepted"] else 3


if __name__=="__main__":
    sys.exit(main())
