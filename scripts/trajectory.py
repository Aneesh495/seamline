"""Evaluate each finite witness once per selected version and replay evidence."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import analyze as core
from analyze import (ROOT, REGISTRY, canonical, checked_json, cue_version, project_file,
                     registry, run, sha256_json, validation, verify_coverage, workspace_scope)
from batch import load_bounded, MAX_REPORT

MODEL=ROOT/"analysis/trajectory.cue"
POLICY_MODEL=ROOT/"analysis/trajectory-policy.cue"


def classify_trajectory(contract,versions,rows):
    with TemporaryDirectory(prefix="seamline-trajectory-native-") as directory:
        file=Path(directory)/"request.json"
        file.write_text(canonical({"request":{"contract":contract,"versions":versions,"rows":rows}})+"\n")
        return checked_json("export",str(MODEL),str(file),"-e","result")



def evaluate_trajectory_policy(report,policy):
    # Only raw stage decisions enter the native policy model. Aggregates
    # received from a host cannot override the trajectory classification.
    rows=[{k:r[k] for k in ("id","witness","stages")} for r in report["rows"]]
    with TemporaryDirectory(prefix="seamline-trajectory-policy-") as directory:
        file=Path(directory)/"request.json"
        file.write_text(canonical({"request":{"contract":report["contract"],"versions":report["versions"],"rows":rows},
                                   "policyRequest":{"policy":policy,"axes":sorted(report["coverage"]["axes"])}})+"\n")
        return checked_json("export",str(MODEL),str(POLICY_MODEL),str(file),"-e","policyResult")


def resolve(contract,versions):
    if (not isinstance(versions,list) or not 2<=len(versions)<=6 or
            not all(isinstance(v,str) and re.fullmatch(r"v[1-9][0-9]?",v) for v in versions) or
            len(set(versions))!=len(versions)):
        raise ValueError("Trajectory needs two to six distinct ordered version names")
    entries=registry()
    if not isinstance(contract,str) or contract not in entries:
        raise ValueError("Unknown trajectory contract")
    entry=entries[contract]
    if any(v not in entry["versions"] for v in versions):
        raise ValueError("Unknown trajectory version")
    controls={entry["versions"][v]["control"] for v in versions if "control" in entry["versions"][v]}
    if len(controls)>1:
        raise ValueError("Versions declare conflicting reference controls")
    return (project_file(entry["schemaFile"],"contracts"),project_file(entry["domainFile"],"analysis"),
            project_file(next(iter(controls)) if controls else entry["control"],"examples"),
            [entry["versions"][v]["definition"] for v in versions])


def context(resolved,policy=None):
    schema,domain,control,_=resolved
    base=core.WORKSPACE if core.WORKSPACE is not None else ROOT
    tool_files=[MODEL,ROOT/"scripts/trajectory.py",ROOT/"scripts/analyze.py",ROOT/"scripts/batch.py"]
    if policy is not None:
        tool_files.append(POLICY_MODEL)
    models=(base/REGISTRY,schema,domain,control)
    sources={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in tool_files}
    prefix="workspace/" if core.WORKSPACE is not None else ""
    sources.update({prefix+p.relative_to(base).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in models})
    result={"format":"seamline-trajectory-receipt-v1","cueVersion":cue_version(),"sourceFiles":sources}
    if policy is not None:
        result["policyInput"]=policy
    return result


def seal_trajectory(contract,versions,jobs=4,policy=None):
    if type(jobs) is not int or not 1<=jobs<=8:
        raise ValueError("Invalid worker count")
    if policy is not None and not isinstance(policy,dict):
        raise ValueError("Trajectory policy must be a JSON object")
    resolved=resolve(contract,versions)
    bound=context(resolved,policy)
    schema,domain,control,definitions=resolved
    compiled=run("eval",str(schema))
    if compiled.returncode:
        raise RuntimeError("Contract schema does not compile")
    for definition in definitions:
        if validation(definition,control,schema):
            raise RuntimeError("Reference acceptance control failed")
    domain_data=checked_json("export",str(domain))
    witnesses,coverage=domain_data["witnesses"],domain_data["coverage"]
    if not isinstance(witnesses,list) or not 1<=len(witnesses)<=4096:
        raise ValueError("Trajectory requires one to 4096 finite witnesses")
    covered=verify_coverage(witnesses,coverage)
    reference=core.load_unique_json(control,"reference")
    with TemporaryDirectory(prefix="seamline-trajectory-") as directory:
        folder=Path(directory)
        def evaluate(item):
            index,witness=item
            encoded=canonical(witness)
            fixture=folder/f"{index}.json"
            fixture.write_text(encoded+"\n")
            stages=[]
            for name,definition in zip(versions,definitions,strict=True):
                errors=validation(definition,fixture,schema)
                stages.append({"version":name,"accepted":not errors,"rejections":errors})
            return {"id":sha256_json(witness),"witness":witness,"stages":stages}
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows=list(pool.map(evaluate,enumerate(witnesses)))
    report=classify_trajectory(contract,versions,rows)
    report.update(format="seamline-trajectory-v1",coverage=covered,referenceWitness=reference,receipt=bound)
    if policy is not None:
        report["policy"]=evaluate_trajectory_policy(report,policy)
    if context(resolve(contract,versions),policy)!=bound:
        raise RuntimeError("Trajectory source or runtime changed during evaluation")
    bound["reportSHA256"]=sha256_json(report)
    if len(canonical(report).encode())>MAX_REPORT:
        raise ValueError("Trajectory report exceeds verification limit")
    return report


def verify_trajectory(report,jobs=4,expected=None):
    if not isinstance(report,dict) or report.get("format")!="seamline-trajectory-v1":
        raise ValueError("Unknown trajectory report")
    receipt=report.get("receipt")
    if not isinstance(receipt,dict) or set(receipt) not in ({"format","cueVersion","sourceFiles","reportSHA256"},
            {"format","cueVersion","sourceFiles","reportSHA256","policyInput"}):
        raise ValueError("Unknown or incomplete trajectory receipt")
    digest=receipt["reportSHA256"]
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("Invalid trajectory digest")
    unsigned=report|{"receipt":{k:v for k,v in receipt.items() if k!="reportSHA256"}}
    if sha256_json(unsigned)!=digest or (expected is not None and digest!=expected):
        raise ValueError("Trajectory digest mismatch")
    policy=receipt.get("policyInput")
    if "policyInput" in receipt and not isinstance(policy,dict):
        raise ValueError("Invalid recorded trajectory policy")
    rebuilt=seal_trajectory(report.get("contract"),report.get("versions"),jobs,policy)
    if canonical(rebuilt)!=canonical(report):
        raise ValueError("Trajectory report differs from native replay")
    return {"verified":True,"reportSHA256":digest,"counts":rebuilt["counts"],
            "policyPassed":rebuilt["policy"]["passed"] if policy is not None else None}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--contract")
    parser.add_argument("--versions",nargs="+")
    parser.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    parser.add_argument("--workspace",type=Path)
    parser.add_argument("--policy",type=Path)
    parser.add_argument("--verify-report",type=Path)
    parser.add_argument("--expected-sha256")
    args=parser.parse_args()
    try:
        with workspace_scope(args.workspace):
            if args.verify_report:
                if args.contract is not None or args.versions is not None or args.policy is not None:
                    raise ValueError("Trajectory verification uses its recorded versions")
                if args.expected_sha256 is not None and not re.fullmatch("[0-9a-f]{64}",args.expected_sha256):
                    raise ValueError("Invalid expected digest")
                report=verify_trajectory(load_bounded(args.verify_report,MAX_REPORT),args.jobs,args.expected_sha256)
            else:
                if args.contract is None or args.versions is None or args.expected_sha256 is not None:
                    raise ValueError("Trajectory needs contract and ordered versions")
                policy=load_bounded(args.policy,1024*1024) if args.policy else None
                if args.policy is not None and not isinstance(policy,dict):
                    raise ValueError("Trajectory policy must be a JSON object")
                report=seal_trajectory(args.contract,args.versions,args.jobs,policy)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,RecursionError,subprocess.TimeoutExpired) as exc:
        print(f"seamline: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    return 3 if report.get("policyPassed") is False or report.get("policy",{}).get("passed") is False else 0


if __name__=="__main__":
    sys.exit(main())
