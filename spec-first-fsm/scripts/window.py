"""Bounded histories with shared state, failed attempts and per-task receipts."""
from collections import Counter, deque
import json


def prepare(c,g,actions,dom):
    c.keys(g,"kind from where plans observe always finish require_accept")
    c.require(type(g["require_accept"]) is bool, "须声明是否要求每步都接受")
    return (c.plan_steps(g,actions,dom), *[c.compile_pred(g[k],dom,"$") for k in ("where","always","finish")])


def evaluate(c,g,compiled,states,contexts,matrix,forward,starts,adj,cap):
    plans,where,safe,done=compiled
    roots=[i for i in forward if where(states[i])]
    actors=sorted(plans)
    total=sum(map(len,plans.values()))
    c.require(total<=min(cap,512),"计划窗口过长，应按提交点切片")
    ctx_ids={c.canonical(ctx):j for j,ctx in enumerate(contexts)}
    lookup={(r["src"],r["op"],r["context"]):r for r in matrix}
    ids={a:[ctx_ids.get(c.canonical(ctx)) for op,ctx in steps] for a,steps in plans.items()}
    counts=Counter()
    for k in ("runs","unsafe","unfinished","with_rejections","unresolved","serial","mixed"):
        counts[k]=0
    examples={}
    outcomes=Counter()
    def sample(kind,root,i,path,**extra):
        if kind not in examples or len(path)<len(examples[kind]["steps"]):
            examples[kind]=dict(start=states[root],prefix=c.trace(forward,root),
                                steps=list(path),after=states[i],**extra)
    # Each transition increments exactly one offset. Breadth-first ordering finalizes
    # the multiplicity before expansion. Keep every history bit used by a future test.
    q=deque()
    pending={}
    def push(root,i,offset,path,bad,rejected,ordered,n):
        last=path[-1]["actor"] if ordered and path else None
        key=(root,i,offset,bad,rejected,ordered,last)
        if key in pending:
            pending[key][1]+=n
        else:
            c.require(expanded+len(q)+1<=cap and (len(q)+1)*len(path)<=cap,
                      "交错窗口超出预算，不能按已见前缀宣布通过")
            pending[key]=[path,n]
            q.append(key)
    expanded=represented=0
    for i in roots:
        push(i,i,(0,)*len(actors),(),False,False,True,1)
    while q:
        key=q.popleft()
        root,i,offset,bad,rejected,ordered,_=key
        path,n=pending.pop(key)
        represented+=n
        expanded+=1
        c.require(expanded<=cap,"交错窗口超过预算")
        if not safe(states[i]):
            bad=True
            sample("safety",root,i,path)
        if len(path)==total:
            counts["runs"]+=n
            counts["serial" if ordered else "mixed"]+=n
            counts["unsafe"]+=n*int(bad)
            counts["with_rejections"]+=n*int(rejected)
            if not done(states[i]):
                counts["unfinished"]+=n
                sample("finish",root,i,path)
            outcomes[c.canonical({k:states[i][k] for k in g["observe"]})]+=n
            continue
        for j,actor in enumerate(actors):
            pos=offset[j]
            if pos==len(plans[actor]):
                continue
            op,ctx=plans[actor][pos]
            r=lookup.get((i,op,ids[actor][pos]))
            if not r or r["decision"] not in ("allow","deny") or (r["decision"]=="allow" and not r["targets"]):
                counts["unresolved"]+=n
                sample("unknown",root,i,path,next_op=op,next_context=ctx)
                continue
            new=offset[:j]+(pos+1,)+offset[j+1:]
            serial=ordered and (pos==0 or path[-1]["actor"]==actor)
            denied=r["decision"]=="deny"
            for t in ([i] if denied else r["targets"]):
                e=dict(actor=actor,src=i,dst=t,op=op,context=r["context"],decision=r["decision"],rule=r["rules"][0])
                hist=path+(e,)
                if denied:
                    sample("rejected",root,i,hist)
                push(root,t,new,hist,bad,rejected or denied,serial,n)
    issues=[]
    if not roots or not counts["runs"] or counts["unresolved"]:
        issues.append("窗口起点、步骤或完整执行缺失")
    if "safety" in examples:
        issues.append("窗口中间状态违反安全条件")
    if "finish" in examples:
        issues.append("窗口结束条件未满足")
    if g["require_accept"] and "rejected" in examples:
        issues.append("窗口内必须成功的请求被拒绝")
    return dict(kind="window",issues=issues,counts=dict(counts),roots=roots,examples=examples,
                search=dict(expanded=expanded,represented=represented),
                outcomes=[dict(final=json.loads(k),runs=v) for k,v in sorted(outcomes.items())])


def render(k,q,s,step):
    a=q["counts"]
    lines=[f"- {k}　完整执行 {a['runs']} 条，含串行 {a['serial']} 条、混合 {a['mixed']} 条。未决前缀 {a['unresolved']} 条。",
           f"  - 曾违反安全条件 {a['unsafe']} 条，结尾不满足 {a['unfinished']} 条，出现拒绝 {a['with_rejections']} 条。计数可能重叠。"]
    for key,title in (("safety","最短违规前缀"),("finish","未达结尾条件"),("rejected","最早拒绝"),("unknown","未决前缀")):
        w=q["examples"].get(key)
        if w:
            seq=" → ".join(e["op"]+("（拒绝）" if e["decision"]=="deny" else "") for e in w["steps"])
            lines.append("  - "+title+"　"+(seq or "窗口起点")+"。此时 "+json.dumps(w["after"],ensure_ascii=False))
    for v in q["outcomes"][:6]:
        lines.append(f"  - {v['runs']} 条到达 "+json.dumps(v["final"],ensure_ascii=False))
    return lines
