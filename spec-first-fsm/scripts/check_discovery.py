"""Independent small-domain check on an existing discovery record. Never calls Z3."""
import argparse
import hashlib
import itertools
import json
from math import prod
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as require


def verify_pauses(data,worlds):
    """Check a Z3 screening record using only the enumerated reachable behaviors."""
    r=data["result"]
    held=set(data["answers"]["deferred"])
    review=(data.get("reply_bundle") or {}).get("review")
    if review:
        held.update(row["topic"] for row in review["claims"]
                    if row["kind"]=="defer" and row["id"] in review["active"])
    keys=sorted(held)
    questions={q["id"]:q["options"] for q in r["questions"]}
    require(sorted(held&questions.keys())==r.get("deferred",[]) and
            sorted(held-questions.keys())==r.get("held_outside",[]),"暂缓范围与实际记录不符")
    if not held or held-questions.keys() or held==questions.keys():
        require("protected" not in r,"存在无来源的暂缓检查")
        return True
    guard=r.get("protected")
    if not guard or guard.get("unknown"):return False
    projected=[(w,tuple(w[k] for k in keys)) for w,_ in worlds.values()]
    all_rows={row for _,row in projected}
    require(guard["holds"]==keys and guard["count"]==len(all_rows),"暂缓组合计数不符")
    blockers=guard["blocked"]
    require(blockers.keys()<=questions.keys()-held,"受牵连的问题不在候选范围内")
    for key in questions.keys()-held:
        possible={v:set() for v in questions[key]}
        for w,row in projected:possible[w[key]].add(row)
        if key not in blockers:
            require(all(rows==all_rows for rows in possible.values()),"遗漏会排除暂缓组合的选项")
            continue
        note=blockers[key]
        require(set(note["lost"])==held and note["answer"] in possible and
                tuple(note["lost"][k] for k in keys) in all_rows-possible[note["answer"]],
                "未能重现暂缓组合被排除")
    return True


def inspect(folder,cap=20000):
    def read(k):
        return json.loads((folder/k).read_text(encoding="utf-8-sig"),object_pairs_hook=core.unique)
    data=read("round.json")
    require(data["seal"]==core.digest({k:v for k,v in data.items() if k!="seal"}),"问答摘要不符")
    for name,file in (("brief_hash","brief.json"),("review_hash","review.md")):
        require(data[name]==hashlib.sha256((folder/file).read_bytes()).hexdigest(),"输入或审阅材料被改动")
    r=data["result"]
    if r["status"]=="unknown":return {"status":"unknown","checked":False}
    b=read("brief.json")
    a=data["answers"]
    initial=b["initial"]
    events=b["events"]
    cells={s+"."+e:[k for k,v in event["outcomes"].items() if s in v.get("at",b["states"])]
           for s in b["states"] for e,event in events.items()}
    for fact in b["rules"]:
        key=fact["at"]+"."+fact["on"]
        cells[key]=[v for v in cells[key] if v==fact["result"]]
    for key,ans in a["picks"].items():
        cells[key]=[v for v in cells[key] if v==ans["choice"]]
    total=prod(map(len,cells.values()))
    if total>cap or total*len(cells)*max(1,len(events))>5000000:
        return dict(status="over_budget",checked=False,combinations=total)
    def move(world,s,e):
        k=world[s+"."+e]
        outcome=events[e]["outcomes"][k]
        t=outcome["to"]
        return (s if t=="=" else t),k,outcome.get("emit",[])
    def path(world,steps):
        s=initial
        emissions=[]
        for state,e,k in steps:
            t,choice,emit=move(world,s,e)
            require(state==s and choice==k,"路径与候选不符")
            emissions.extend(emit)
            s=t
        return s,emissions
    def reachable(world,s):
        live={s}
        while True:
            following=live|{move(world,x,e)[0] for x in live for e in events}
            if live==following:return live
            live=following
    def repeated(world,live):
        result=set()
        for s,e in itertools.product(live,events):
            t,k,emit=move(world,s,e)
            if not emit:continue
            for u,f in itertools.product(reachable(world,t),events):
                result.update(set(emit)&set(move(world,u,f)[2]))
        return result
    def compare_order(w,s,e,f):
        t,x,_=move(w,s,e)
        u,y,_=move(w,t,f)
        return u,dict([(e,x),(f,y)])
    all_effects=set()
    all_orders=set()
    lost=set()
    worlds={}
    target={g["value"] for g in b["obligations"] if g["kind"]=="reach"}
    avoid={g["value"] for g in b["obligations"] if g["kind"]=="avoid"}
    once={g["value"] for g in b["obligations"] if g["kind"]=="once"}|set(a["once"])
    feasible=0
    for entries in itertools.product(*cells.values()):
        w=dict(zip(cells,entries))
        live=reachable(w,initial)
        if not target<=live or avoid&live:continue
        repeats=repeated(w,live)
        if once&repeats:continue
        feasible+=1
        subset={k:v for k,v in w.items() if k.split(".")[0] in live}
        tag=core.digest(subset)
        if tag in worlds:continue
        worlds[tag]=(subset,live)
        all_effects.update(repeats)
        for s in live:
            lost.update((s,g) for g in target-reachable(w,s))
            for e,f in itertools.combinations(events,2):
                if "deny" in (w[s+"."+e],w[s+"."+f]):continue
                if compare_order(w,s,e,f)!=compare_order(w,s,f,e):
                    all_orders.add((s,e,f))
    require((not feasible)==(r["status"]=="conflict"),"冲突判定不符")
    if feasible:
        for tag,w in r["witnesses"].items():
            require(tag in worlds and worlds[tag][0]==w,"候选没有真实解")
        for v in r["repeats"]:
            w=worlds[v["candidate"]][0]
            require(path(w,v["steps"])[1].count(v["effect"])>=2,"未重现重复后果")
        require(all_effects=={t["effect"] for t in r["repeats"]},"遗漏重复后果")
        require(all_orders=={(v["first"][0][0],v["first"][0][1],v["second"][0][1]) for v in r["order_changes"]},
                "遗漏可交换但结果不同的操作")
        for v in r["order_changes"]:
            w=worlds[v["candidate"]][0]
            for seq in ("first","second"):path(w,v["prefix"]+v[seq])
            s,e,_=v["first"][0]
            f=v["second"][0][1]
            require(compare_order(w,s,e,f)!=compare_order(w,s,f,e),"交错证据没有差异")
        if "lost_goals" in r:
            require(lost=={(x["at"],x["goal"]) for x in r["lost_goals"]},"未覆盖无法恢复的阶段")
            for x in r["lost_goals"]:
                w=worlds[x["candidate"]][0]
                require(path(w,x["steps"])[0]==x["at"] and x["goal"] not in reachable(w,x["at"]),"仍有恢复路径")
        lives=[v[1] for v in worlds.values()]
        require(set(r["impossible_states"])==set(b["states"])-set.union(*lives),"不可达阶段不符")
        if "different_path" in r:
            require(set(r["different_path"])==set.intersection(*lives)-set(r["shared_paths"]),"共用路径判定不符")
        for cell,k in r["fixed"].items():
            require(all(w.get(cell)==k for w,_ in worlds.values()),"某个候选违背已确定的行为")
        for q in r["questions"]:
            require({w.get(q["id"]) for w,_ in worlds.values()}==set(q["options"]),"问题漏列或多列结果")
            for w,_ in worlds.values():
                require(path(w,q["prefix"])[0]==q["at"],"前缀不被所有候选共享")
            for k,tag in q["options"].items():
                require(worlds[tag][0][q["id"]]==k,"选项见证不符")
        require((len(worlds)==1)==(not r["questions"]),"没有区分所有可观察行为")
        if not verify_pauses(data,worlds):
            return dict(status="missing_pause_proof",checked=False)
    return dict(checked=True,restricted_combinations=total,feasible=feasible,distinct_behaviors=len(worlds),
                questions=len(r.get("questions",[])),status=r["status"])


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("round",type=Path)
    args=ap.parse_args()
    try:
        result=inspect(args.round)
        print(json.dumps(result,ensure_ascii=False))
        sys.exit(0 if result["checked"] else 3)
    except (ValueError,TypeError,KeyError,OSError,IndexError) as e:
        print("复核失败",e,file=sys.stderr)
        sys.exit(2)
