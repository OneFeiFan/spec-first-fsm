"""Inclusive, integer-time deadlines over explicitly bounded edge durations."""
from collections import defaultdict


def prepare(c,g,actions,dom):
    c.keys(g,"kind from where target unit limit durations control")
    c.require(c.label(g["unit"]) and type(g["limit"]) is int and g["limit"]>=0, "须给单位和非负整数期限")
    ctrl=g["control"]
    c.require(isinstance(ctrl,list) and len(ctrl)==len(set(ctrl)) and set(ctrl)<=set(dom["@"]),
              "请列出操作者能选择的输入")
    allowed={r["id"] for rows in actions.values() for r,_,_ in rows if r["decision"]=="allow"}
    costs=g["durations"]
    c.require(isinstance(costs,dict) and set(costs)==allowed,"所有允许分支均须显式给出时长，不能默认为零")
    for k,v in costs.items():
        c.require(isinstance(v,list) and len(v)==2 and all(type(n) is int for n in v)
                  and 0<=v[0]<=v[1],k+" 需要非负整数时长闭区间")
    return c.compile_pred(g["where"],dom,"$"),c.compile_pred(g["target"],dom,"$")


def evaluate(c,g,compiled,states,contexts,matrix,forward,starts,adj,cap):
    where,target=compiled
    roots=[i for i in forward if where(states[i])]
    wanted={i for i,s in enumerate(states) if target(s)}
    rev=defaultdict(list)
    for i,edges in adj.items():
        for t,e in edges:
            rev[t].append((i,e))
    back=c.explore(wanted,rev)
    p=c.progress(dict(control=g["control"],require="inevitable"),roots,wanted,forward,back,adj,matrix,contexts,cap)
    cost=g["durations"]
    limit=g["limit"]
    work=0
    # Values are lexicographic (elapsed time, steps). A zero-time loop cannot prove completion.
    best={t:(0,0) for t in wanted}
    strategy=best.copy()
    choices=defaultdict(lambda:defaultdict(list))
    for r in matrix:
        if r["src"] not in forward:
            continue
        chosen=tuple((k,contexts[r["context"]][k]) for k in g["control"])
        choices[r["src"]][r["op"],chosen].append(r)
    policy={}
    def extend(t,d,v):
        return v[t][0]+d,v[t][1]+1
    for _ in range(len(states)):
        nb,ns=best.copy(),strategy.copy()
        for i in forward:
            if i in wanted:
                continue
            work+=len(adj[i])
            opts=[extend(t,cost[e["rule"]][0],best) for t,e in adj[i] if t in best]
            if opts and (i not in best or min(opts)<best[i]):
                nb[i]=min(opts)
            for (op,ctrl),rows in choices[i].items():
                work+=sum(1+len(r["targets"]) for r in rows)
                if not all(r["targets"] and all(t in strategy for t in r["targets"]) for r in rows):
                    continue
                value=max(extend(t,cost[r["rules"][0]][1],strategy) for r in rows for t in r["targets"])
                if i not in ns or value<ns[i]:
                    ns[i]=value
                    policy[str(i)]=dict(op=op,choose=dict(ctrl),upper=value[0],rank=value[1])
            c.require(work<=cap,"时间分析超过预算，请缩小状态切片")
        if nb==best and ns==strategy:
            break
        best,strategy=nb,ns
    ranks=p["all_paths_bound"]
    worst={t:0 for t in wanted}
    for rank,i in sorted((r,int(t)) for t,r in ranks.items() if r):
        worst[i]=max(cost[e["rule"]][1]+worst[t] for t,e in adj[i])
    def bound(values,project):
        return max(project(values[i]) for i in roots) if roots and all(i in values for i in roots) else None
    bounds=dict(possible=bound(best,lambda v:v[0]),strategy=bound(strategy,lambda v:v[0]),
                inevitable=bound(worst,lambda v:v))
    issues=[]
    if not any(t not in wanted for t in roots):
        issues.append("期限目标没有非平凡的可达起点")
    obstruction=p.get("obstruction")
    late=None
    if obstruction:
        issues.append("存在停滞或循环，不能保证期限内到达")
    elif bounds["inevitable"] is not None and bounds["inevitable"]>limit:
        issues.append("所有执行都会到达，但有执行超过期限")
        # Earliest step crossing the limit. For equal state and depth the largest elapsed time dominates.
        seen={i:(0,i,[]) for i in roots if i not in wanted}
        while seen and not late:
            nxt={}
            for i,(elapsed,root,path) in seen.items():
                for t,e in adj[i]:
                    work+=1
                    c.require(work<=cap,"期限反例搜索超出预算")
                    dt=cost[e["rule"]][1]
                    end=elapsed+dt
                    hist=path+[dict(e,duration=dt,elapsed=end)]
                    if end>limit:
                        late=dict(root=root,prefix=c.trace(forward,root),path=hist,elapsed=end)
                        break
                    if t not in wanted and (t not in nxt or end>nxt[t][0]):
                        nxt[t]=(end,root,hist)
                if late:
                    break
            seen=nxt
        c.require(late is not None,"未找到时间反例，不能判定")
    return dict(kind="deadline",issues=issues,unit=g["unit"],limit=limit,roots=roots,
                bounds=bounds,within={k:v is not None and v<=limit for k,v in bounds.items()},
                upper_steps=bound({int(i):n for i,n in ranks.items()},lambda n:n),policy=policy,
                obstruction=obstruction,late=late,failures=p["failures"])


def render(k,q,s,step):
    u=q["unit"]
    lines=[f"- {k}　从 {len(q['roots'])} 个可达起点计，期限 {q['limit']} {u}，含端点。"]
    for key,title in (("possible","每个起点各有一条路径"),("strategy","操作者选择，外部决定耗时和结果"),
                      ("inevitable","所有允许执行（业务要求）")):
        n=q["bounds"][key]
        value=("没有有限保证" if n is None else str(n)+" "+u+("，期限内" if q["within"][key] else "，超时"))
        lines.append("  - "+title+"　"+value)
    if q["upper_steps"] is not None:
        lines.append(f"  - 所有允许执行的步数上界为 {q['upper_steps']}。时间上界另按各分支时长计算。")
    if q["late"]:
        lines.append("  - 首次超期的最短前缀　"+"，".join(
            f"{step(e)} 用 {e['duration']} {u}，累计 {e['elapsed']} {u}" for e in q["late"]["path"]))
    if q["obstruction"]:
        w=q["obstruction"]
        if w["prefix"]:
            lines.append("  - 计时前　"+"，".join(map(step,w["prefix"])))
        if w["stem"]:
            lines.append("  - 计时后　"+"，".join(map(step,w["stem"])))
        lines.append("  - 可重复的等待　"+"，".join(map(step,w["cycle"])) if w["cycle"]
                     else f"  - 状态 #{w['dead_end']} 已无后继，目标未达成。")
    return lines
