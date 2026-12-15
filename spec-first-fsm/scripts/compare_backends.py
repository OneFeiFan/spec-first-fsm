"""Compare fixed queries. Reuse existing output by default when auditing a delivered run."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

SK=Path(__file__).resolve().parents[1]
DATA=SK/"assets"/"scale"


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(b,label):
    if not b:raise ValueError(label)


def audit(row,root):
    name=row["name"]
    model=SK/row["model"]
    query=SK/row["query"]
    hashes=digest(model),digest(query)
    chosen={}
    budgets=set()
    # Subdirectories are chronological algorithm revisions, never best-of timing selection.
    for sub in ("","tuned","compact"):
        folder=root/sub/name
        if not (folder/"summary.json").is_file():continue
        summary=read(folder/"summary.json")
        verify((summary["model_sha256"],summary["query_sha256"])==hashes,"input drift "+name)
        budgets.add((summary["budget_ms"],summary["state_cap"],summary["memory_mib"]))
        for r in summary["results"]:
            tag=r["engine"]
            if r["verdict"]!="UNKNOWN":
                verify((r["model_sha256"],r["query_sha256"])==hashes,"worker input drift "+name)
                raw=read(folder/(tag+".json"))
                verify(all(raw.get(k)==v for k,v in r.items() if k!="wall_ms"),"output mismatch "+name)
                if r["verdict"]=="SAT":
                    w=raw["witness"]
                    verify(r["replayed"] and len(w if isinstance(w,list) else w["steps"])==r["length"],
                           "witness not verified "+name)
                verify(r["verdict"]==("SAT" if row["expected_length"] is not None else "UNSAT")
                       and row["expected_length"]==r.get("length"),"unexpected outcome "+name)
                if tag in chosen and chosen[tag][0]["verdict"]!="UNKNOWN":
                    prev=chosen[tag][0]
                    verify((prev["verdict"],prev.get("length"))==(r["verdict"],r.get("length")),"revision disagreement")
            chosen[tag]=(r,sub or "original")
    verify(len(budgets)==1 and set(chosen)=={"explicit","z3"},"missing pair or unequal limits "+name)
    done=[r for r,v in chosen.values() if r["verdict"]!="UNKNOWN"]
    if len(done)==2:
        verify(len({(r["scope"],r["verdict"],r.get("length")) for r in done})==1,"disagreement "+name)
    limit,cap,mem=next(iter(budgets))
    result=dict(name=name,group=row["group"],comparison=["unknown","single","agree"][len(done)],
                limit_ms=limit,state_cap=cap,memory_mib=mem,model_sha256=hashes[0],query_sha256=hashes[1])
    for tag in ("explicit","z3"):
        r,revision=chosen[tag]
        result[tag+"_revision"]=revision
        for key in ("verdict","length","analysis_ms","z3_check_ms","wall_ms","peak_mib","reason"):
            result[tag+"_"+key]=r.get(key)
    return result


def run(row,out,i):
    name=row["name"]
    ms=6000 if row["group"] in ("jobs","depth","mixed") else 15000
    cmd=[sys.executable,"-I","-B","-X","utf8",SK/"scripts/dual.py",SK/row["model"],SK/row["query"],
         "--engine","both","--out",out/name,"--ms",str(ms)]
    if i%2:cmd.append("--reverse")
    r=subprocess.run(cmd)
    verify(r.returncode in (0,3),"backend error or disagreement "+name)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    src=ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--existing",type=Path,help="verify recorded evidence, no solvers run")
    src.add_argument("--run",type=Path,help="new folder for fresh targeted checks")
    ap.add_argument("--case",action="append",help="case name or group")
    ap.add_argument("--csv",type=Path)
    args=ap.parse_args()
    rows=read(DATA/"cases.json")
    known={v[k] for v in rows for k in ("name","group")}
    if args.case and not set(args.case)<=known:ap.error("unknown case or group")
    if args.run and not args.case:ap.error("choose --case to rerun only the affected comparisons")
    if args.run:args.run.mkdir(exist_ok=False,parents=True)
    results=[]
    for i,row in enumerate(rows):
        if args.case and not {row["name"],row["group"]}.intersection(args.case):continue
        if args.run:run(row,args.run,i)
        results.append(audit(row,args.existing or args.run))
    if args.csv:
        with args.csv.open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=results[0].keys())
            w.writeheader()
            w.writerows(results)
    counts=Counter(v["comparison"] for v in results)
    print("checked",len(results),dict(counts))
    if counts["single"] or counts["unknown"]:return 3
    return 0


if __name__=="__main__":sys.exit(main())
