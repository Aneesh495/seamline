"""Transport bounded version graphs to the native CUE route enumerator."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from analyze import ROOT, canonical, checked_json, registry


def evaluate_graph(request):
    if not isinstance(request, dict) or set(request) != {"versions", "edges", "from", "to"}:
        raise ValueError("Invalid route graph request fields")
    # Bound transport before handing the semantic validation to CUE.
    if len(canonical(request).encode()) > 16384:
        raise ValueError("Route graph exceeds input bound")
    with TemporaryDirectory(prefix="seamline-route-") as directory:
        path = Path(directory) / "request.json"
        path.write_text(canonical({"request":request})+"\n")
        return checked_json("export",str(ROOT/"analysis/routes.cue"),str(path),"-e","result")


def migration_edges(entry):
    return ([entry["migration"]] if "migration" in entry else []) + entry.get("migrations", [])


def registered_route(contract,start,end):
    entries=registry()
    if contract not in entries:
        raise ValueError("Unknown contract")
    entry=entries[contract]
    edges=migration_edges(entry)
    request={"versions":sorted(entry["versions"]),
             "edges":[{"from":e["from"],"to":e["to"]} for e in edges],
             "from":start,"to":end}
    return {"comparison":{"contract":contract,"from":start,"to":end},**evaluate_graph(request)}


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--contract",required=True)
    parser.add_argument("--from",dest="start",required=True)
    parser.add_argument("--to",dest="end",required=True)
    args=parser.parse_args()
    try:
        report=registered_route(args.contract,args.start,args.end)
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired,RecursionError) as exc:
        print(f"seamline: {exc}",file=sys.stderr)
        return 2
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    return 0 if report["status"]=="unique" else 3


if __name__=="__main__":
    sys.exit(main())
