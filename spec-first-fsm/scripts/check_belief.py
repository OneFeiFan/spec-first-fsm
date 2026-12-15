"""Independent small-domain replay via bitsets and bounded-horizon induction."""
from collections import defaultdict
from pathlib import Path
from itertools import combinations
import json
import hashlib
import argparse
import sys


def check(x, message):
    if not x:
        raise ValueError(message)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                    separators=(",",":"), allow_nan=False).encode()).hexdigest()


def load(file):
    def unique(pairs):
        check(len(pairs)==len(dict(pairs)), "重复键")
        return dict(pairs)
    return json.loads(file.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)


def verify(folder, cap=1500000):
    case, report = load(folder/"study.json"), load(folder/"analysis.json")
    check(report["seal"] == sha({k:v for k,v in report.items() if k!="seal"}) and
          report["input"] == sha(case), "输入或结果摘要不符")
    if report["status"]=="unknown":
        return dict(checked=False,status="unknown")
    worlds=case["worlds"]
    atoms=[(w,x) for w,data in worlds.items() for x in data["table"]]
    bits={atom:1<<i for i,atom in enumerate(atoms)}
    start=sum({bits[w,x] for w,data in worlds.items() for x in data["start"]})
    edges=defaultdict(dict)
    for (w,s),b in bits.items():
        row=worlds[w]["table"][s]
        check(set(row)==set(case["actions"]),"动作未列全")
        for op,cases in row.items():
            check(cases,"缺失动作结果")
            for label,targets in cases.items():
                check(targets,"后继为空")
                edges[op,label][b]=sum({bits[w,t] for t in targets})
    graph=report["graph"]
    ids=[sum({bits[tuple(x)] for x in node["worlds"]}) for node in graph]
    check(ids[0]==start and len(set(ids))==len(ids),"起点或节点错误")
    # On small inputs, generate even beliefs never reached by the producer.
    full=len(atoms)<=10 and ((1<<len(atoms))*len(edges)*len(atoms)<=cap//2)
    candidates=range(1,1<<len(atoms)) if full else ids
    moves={}
    classes={}
    work=0
    for m in candidates:
        classes[m]=set(worlds[w]["class"] for (w,_),b in bits.items() if m&b)
        moves[m]={}
        if len(classes[m])==1:
            continue
        for (op,label),values in edges.items():
            target=0
            for b,v in values.items():
                if b&m:
                    target|=v
            if target:
                moves[m].setdefault(op,{})[label]=target
            work+=len(values)
            if work>cap:
                return dict(checked=False,status="budget")
    for m,item in zip(ids,graph):
        check(sorted(classes[m])==item["labels"],"候选分类错误")
        actual={op:{o:ids[j] for o,j in branch.items()} for op,branch in item["moves"].items()}
        check(moves[m]==actual,"缺失或额外的隐藏后继")
    def oracle(ops):
        nonlocal work
        distance={start:0}
        frontier={start}
        while frontier:
            nxt={t for m in frontier for op in ops for t in moves[m].get(op,{}).values()}-distance.keys()
            for t in nxt:
                distance[t]=distance[next(iter(frontier))]+1
            frontier=nxt
        win={m:0 for m in distance if len(classes[m])==1}
        depth=0
        while True:
            work+=len(distance)*len(ops)
            if work>cap:raise OverflowError("独立复核超过预算")
            more={m for m in distance.keys()-win.keys() if any(
                set(moves[m][op].values()) <= win.keys() for op in ops)}
            if not more:break
            depth+=1
            win.update({m:depth for m in more})
        return distance,win
    def prove(plan,ops):
        dist,win=oracle(ops)
        check(plan["worst"]==win.get(start) and plan["reached"]==len(dist),"步数或可达错误")
        for field,n in (("split",len(classes[start])-1),("identify",1)):
            path=plan[field]
            shortest=min((d for m,d in dist.items() if len(classes[m])<=n),default=None)
            check((None if path is None else len(path))==shortest,"见证不是最短")
            if path is not None:
                m=start
                for step in path:
                    check(ids[step["from"]]==m and step["op"] in ops,"见证起点或动作错误")
                    m=moves[m][step["op"]][step["seen"]]
                    check(m==ids[step["to"]],"见证无法重放")
                check(len(classes[m])<=n,"结尾没有区分")
        expected=("guaranteed" if start in win else "possible" if plan["identify"] else
                  "partial" if plan["split"] else "indistinguishable")
        check(plan["status"]==expected,"判定错误")
        for i,m in enumerate(ids):
            if m not in dist or len(classes[m])==1: continue
            if m in win:
                rule=plan["policy"][str(i)]
                op=rule["action"]
                check(op in ops and rule["after"]==graph[i]["moves"][op] and
                      rule["worst"]==win[m]==1+max(win[t] for t in moves[m][op].values()),
                      "分支策略不能保证最短完成")
            else:
                replies=plan["obstruction"][str(i)]
                check(set(replies)==set(ops) and all(moves[m][op][obs] not in win for op,obs in replies.items()),
                      "未给出每个动作的阻断回复")
        return expected
    extra=set(case.get("evidence",{}))
    basic=set(case["actions"])-extra
    status=prove(report["current"],basic)
    check(status==report["status"],"当前判定错误")
    reachable,_=oracle(set(case["actions"]))
    check(set(ids)==set(reachable),"遗漏可达节点或多出不可达节点")
    if not report["extra_complete"]:
        return dict(checked=False,base_checked=True,status="extra_unknown")
    needed=set()
    if status!="guaranteed":
        for n in range(1,len(extra)+1):
            for active in combinations(extra,n):
                if start in oracle(basic|set(active))[1]:
                    needed.add(frozenset(active))
            if needed:break
    check(needed=={frozenset(row["add"]) for row in report["minimum_extra"]},"补证组合不完整")
    for row in report["minimum_extra"]:
        check(prove(row["plan"],basic|set(row["add"]))=="guaranteed","补证后仍不能保证区分")
    return dict(checked=True,status=status,states=len(atoms),subsets=len(moves),
                full_powerset=full,reachable=len(ids),work=work)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("round",type=Path)
    ap.add_argument("--budget",type=int,default=1500000)
    args=ap.parse_args()
    try:
        audit=verify(args.round,args.budget)
        print(json.dumps(audit))
        sys.exit(0 if audit["checked"] else 3)
    except OverflowError as exc:
        print(exc,file=sys.stderr)
        sys.exit(3)
    except (ValueError,IndexError,KeyError,TypeError,OSError,RecursionError) as exc:
        print("复核失败",exc,file=sys.stderr)
        sys.exit(2)
