"""Small, targeted checks for v3 examples. Run only the group affected by an edit."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ASSETS=HERE.parent/"assets"/"advanced"
GROUPS={"projection":["docs-shared","docs-bound"],"window":["retry-race","retry-lost","retry-replay"],
        "deadline":["time-wait","time-late","time-bound","time-expire"],"handoff":["seat"],
        "joint":["joint-slow","joint-fast","pair-busy","pair-split"]}
CLEAN={"docs-bound","retry-replay","time-bound","seat","joint-fast","pair-split"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path,obj):
    with path.open("x",encoding="utf-8") as f:
        f.write(json.dumps(obj,ensure_ascii=False,indent=2)+"\n")


def check(ok,label):
    if not ok:
        raise AssertionError(label)


def call(script,*args,code=0):
    r=subprocess.run([sys.executable,"-I","-B","-X","utf8",HERE/(script+".py"),*args],
                     encoding="utf8",capture_output=True,timeout=40)
    check(r.returncode==code,f"{args} expected {code}, got {r.returncode}\n{r.stdout}\n{r.stderr}")


def generate(name,out):
    d=ASSETS/name
    call("prior",d/"brief.json","--out",out/"basis")
    call("spec_only",d/"model.json","--prior",out/"basis/prior.json","--out",out/"result",
         "--freeze",code=0 if name in CLEAN else 1)
    if name=="seat":
        # The teaching contract and independent static observations were collected beforehand.
        # Only associate the new digest for this offline fixture. Never do this for a project.
        evidence=d/"implementation"
        source=evidence/"dispatch.txt"
        obs=read(evidence/"unbound.json")
        review=read(evidence/"review.json")
        lock=out/"result/model.lock.json"
        obs["seal"]=review["seal"]=read(lock)["seal"]
        obs["evidence_sha256"]=hashlib.sha256(source.read_bytes()).hexdigest()
        save(out/"observations.json",obs)
        save(out/"review.json",review)
        call("compare_edges",lock,out/"observations.json","--review",out/"review.json",
             "--source",source,"--out",out/"audit",code=1)


def validate(name,out):
    ok=name in CLEAN
    d=out/"result"
    check((d/"model.lock.json").exists()==ok,name+" wrong lock status")
    r=read(d/("model.lock.json" if ok else "analysis.json"))
    check(r["format"] in (3,6) and bool(r["blockers"])!=ok and r["prior"]==read(out/"basis/prior.json"),
          name+" inconsistent gate")
    check(r["model"]==read(ASSETS/name/"model.json") and r["prior"]["brief"]==read(ASSETS/name/"brief.json"),
          name+" different model or prior")
    s=r["scopes"][-1]
    goals=s["goals"]
    for g in goals.values():
        if g["kind"]=="projection":
            w=g["witness"]
            check(len(g["local"]["reachable"])==3 and not g["local"]["problems"],"single slice")
            if name=="docs-shared":
                check(w and len(w["prefix"])==1 and w["expected"]=="deny" and w["actual"]=="allow"
                      and s["contexts"][w["prefix"][0]["context"]]["doc"]!=w["context"]["doc"],
                      "cross-document witness")
            else:
                check(not w and not g["issues"] and len(s["reachable"])==9 and
                      all(v["counts"]=={"吻合":54,"无干扰":54} for v in g["views"].values()),
                      "missing isolation")
        if g["kind"]=="window":
            a=g["counts"]
            check((a["runs"],a["serial"],a["mixed"],a["unresolved"])==(140,6,134,0),"window coverage")
            check(a["unsafe"]==(84 if name=="retry-race" else 0) and
                  a["with_rejections"]==a["unfinished"]==(58 if name in ("retry-race","retry-lost") else 0),
                  "double delivery or lost receipt")
            if a["unsafe"]:
                check(len(g["examples"]["safety"]["steps"])==4,"nonminimal double delivery")
    if name.startswith(("time-","pair-","joint-")):
        g=next(v for v in goals.values() if v["kind"]=="deadline")
        wanted={"time-wait":None,"time-late":6,"time-bound":5,"time-expire":None,
                "pair-busy":6,"pair-split":4,"joint-slow":13,"joint-fast":11}[name]
        check(g["bounds"]["inevitable"]==wanted and g["within"]["inevitable"]==ok,name+" wrong bound")
        if name.startswith("time-"):
            check(g["bounds"]["strategy"]==5,"manual fallback")
        if name=="time-expire":
            check(g["obstruction"]["dead_end"] is not None and goals["G2"]["bounds"]["inevitable"]==5,
                  "timeout is not a delivery")
        if name=="time-wait":
            check(len(g["obstruction"]["cycle"])==1,"endless wait")
        if wanted and not ok:
            check(g["late"]["path"][-1]["elapsed"]==wanted and
                  all(v["elapsed"]<=g["limit"] for v in g["late"]["path"][:-1]),"late prefix")
    if name=="seat":
        data=read(out/"audit/comparison.json")
        check(s["decisions"]=={"allow":8,"deny":52} and data["seal"]==r["seal"],"seat contract")
        check(data["by_kind"]=={"matches":8,"forbidden_accepted":1,"wrong_successor":1,
                               "required_blocked":1,"unmapped":1} and len(data["unobserved"])==49,
              "audit classification")
        check(data["mapping_gaps"][0]["op"]=="suspend" and data["conflicts_without_prefix"]==[9]
              and data["proof_gaps"] and [t["first_difference"] for t in data["traces"]]==[5,7,None,10],
              "standalone vs continuous evidence")
    print("PASS",name)


def guards(existing):
    """Only exercise new gates, reusing previously generated example evidence."""
    with tempfile.TemporaryDirectory(prefix="fsm-guard-") as tmp:
        work=Path(tmp)
        bound=ASSETS/"time-bound"
        prior=existing/"time-bound/basis/prior.json"
        wrong=read(bound/"model.json")
        wrong["sources"]["S3"]["text"]="改写原句"
        save(work/"wrong.json",wrong)
        call("spec_only",work/"wrong.json","--prior",prior,"--freeze","--out",work/"wrong",code=1)
        check(not (work/"wrong/model.lock.json").exists() and
              any("sources" in b for b in read(work/"wrong/analysis.json")["blockers"]),"source contamination")
        call("spec_only",bound/"model.json","--freeze","--out",work/"unbound",code=1)
        check(any("--prior" in b for b in read(work/"unbound/analysis.json")["blockers"]),"missing prior")
        invalid=read(bound/"model.json")
        invalid["goals"]["G1"]["durations"].pop("Asend")
        save(work/"no-time.json",invalid)
        call("spec_only",work/"no-time.json","--prior",prior,"--out",work/"no-time",code=2)
        call("spec_only",bound/"model.json","--prior",prior,"--freeze",
             "--budget","1","--out",work/"limit",code=2)
        check(not (work/"limit").exists(),"budget treated as success")
        seat=existing/"seat"
        call("compare_edges",seat/"result/model.lock.json",seat/"observations.json",
             "--source",bound/"brief.json","--out",work/"wrong-source",code=2)
        check(not (work/"wrong-source").exists(),"unrelated evidence accepted")
        # When the frame blocks all results, give a concrete diagnosis even with an index.
        incomplete=read(ASSETS.parent/"review.json")
        incomplete["operations"]["submit"][0]["writes"]=["phase"]
        save(work/"frame.json",incomplete)
        call("spec_only",work/"frame.json","--freeze","--out",work/"frame",code=1)
        s=read(work/"frame/analysis.json")["scopes"][-1]
        check(any(row.get("frame_example",{}).get("blocked_fields")==["pending"]
                  for row in s["matrix"]),"missing frame witness")
        # An open prefix must survive aggregation, including its multiplicity.
        name="retry-replay"
        unknown=read(ASSETS/name/"model.json")
        branch=unknown["operations"]["ackA"][0]
        unknown["operations"]["ackA"][0]={k:branch[k] for k in ("when","from","id")}
        unknown["operations"]["ackA"][0]["decision"]="open"
        save(work/"open.json",unknown)
        call("spec_only",work/"open.json","--prior",existing/name/"basis/prior.json",
             "--freeze","--out",work/"open",code=3 if unknown["invariants"] else 1)
        g=read(work/"open/analysis.json")["scopes"][-1]["goals"]["G1"]
        check(g["counts"]["unresolved"] and g["counts"]["runs"]==0 and g["issues"],
              "unknown interleaving passed")
        # A partially supported handoff remains incomplete even with a matching individual row.
        only=read(seat/"observations.json")
        only.update(observations=only["observations"][:1],traces=[])
        save(work/"one.json",only)
        call("compare_edges",seat/"result/model.lock.json",work/"one.json",
             "--source",ASSETS/"seat/implementation/dispatch.txt","--out",work/"gap",code=3)
        check(len(read(work/"gap/comparison.json")["unobserved"])==59,"evidence gaps")
    print("PASS guards")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",action="append",choices=[*GROUPS,"guards"],required=True)
    dest=p.add_mutually_exclusive_group()
    dest.add_argument("--out",type=Path,help="keep newly generated cases in this directory")
    dest.add_argument("--existing",type=Path,help="read recorded results without rerunning the solver")
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="fsm-advanced-") as tmp:
        root=a.existing or a.out or Path(tmp)
        for group in dict.fromkeys(a.case):
            if group=="guards":
                if not a.existing:
                    p.error("guards 只需用 --existing 指定现有演示目录")
                guards(root)
                continue
            for name in GROUPS[group]:
                if not a.existing:
                    (root/name).mkdir(parents=True,exist_ok=False)
                    generate(name,root/name)
                validate(name,root/name)


if __name__=="__main__":
    main()
