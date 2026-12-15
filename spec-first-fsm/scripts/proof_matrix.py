"""Z3 relation equivalence and exact progress games for finite complete matrices."""
from collections import defaultdict
import z3 as z
from proof_base import need
from symbolic import language
import spec_only as core


def match_state(vec,actual,lit):
    return z.And(*[vec[k]==lit(v) for k,v in actual.items()])


def certify_relation(m,scope,s,budget):
    """Check both inclusions for legal states, initial set, guards and successors."""
    _,lit,variables,domain,expr=language(z)
    _,dom,inputs=scope
    x=variables("x_",dom)
    y=variables("y_",dom)
    c=variables("c_",inputs)
    def legal(sv):
        return z.And(domain(sv,dom),*[expr(v["test"],sv) for v in m["invariants"].values()])
    def entries(sv,values):
        return [match_state(sv,v,lit) for v in values]
    pre=entries(x,s["states"])
    post=entries(y,s["states"])
    contexts=entries(c,s["contexts"])
    budget.exclude(z.Or(z.Xor(legal(x),z.Or(*pre)),z.Xor(domain(c,inputs),z.Or(*contexts)),
                        z.Xor(z.And(legal(x),expr(m["initial"]["test"],x)),
                              z.Or(*[pre[i] for i in s["initial"]]))),"状态、输入或初态不等价")
    table={(r["src"],r["context"],r["op"]):r for r in s["matrix"]}
    rows=len(pre)*len(contexts)*len(m["operations"])
    need(len(table)==len(s["matrix"])==rows,"操作矩阵不全或重复")
    for op,rules in m["operations"].items():
        budget.left()
        guards=[expr(r["when"],x,c) for r in rules]
        # A valid partition must cover every pair exactly once.
        complete=z.PbEq([(b,1) for b in guards],1)
        bad=[z.Not(complete)]
        for rule,guard in zip(rules,guards):
            need(rule["decision"]!="open","存在未决分支，禁止冻结")
            expected=[]
            edges=[]
            for i,src in enumerate(pre):
                for j,ctx in enumerate(contexts):
                    r=table[i,j,op]
                    if rule["id"] not in r["rules"]:continue
                    need(r["rules"]==[rule["id"]] and r["decision"]==rule["decision"],"规则或判定不一致")
                    cell=z.And(src,ctx)
                    expected.append(cell)
                    if rule["decision"]=="allow":
                        need(bool(r["targets"]),op+" 无后继")
                        edges.append(z.And(cell,z.Or(*[post[t] for t in r["targets"]])))
                    else:
                        need(not r["targets"],"拒绝却产生了成功边")
            bad.append(z.Xor(guard,z.Or(*expected)))
            if rule["decision"]=="allow":
                result=z.And(guard,legal(y),expr(rule["post"],x,c,y),
                             *[x[k]==y[k] for k in x if k not in rule["writes"]])
                bad.append(z.Xor(result,z.Or(*edges)))
        budget.exclude(z.And(legal(x),domain(c,inputs),z.Or(*bad)),op+" 的矩阵与 Z3 关系有差异")
    # Distances from the initial set certify that no cyclic unreachable island was added.
    n=len(pre)
    dist=[z.Int(f"dist_{i}") for i in range(n)]
    incoming=defaultdict(set)
    for r in s["matrix"]:
        for t in r["targets"]:incoming[t].add(r["src"])
    solver=z.Solver()
    for i in range(n):
        solver.add(dist[i]>=-1,dist[i]<=n)
        if i in s["initial"]:
            solver.add(dist[i]==0)
        else:
            # A positive-length loop cannot shorten the distance to its own source.
            preds=[z.If(dist[j]>=0,dist[j]+1,-1) for j in sorted(incoming[i]) if j!=i]
            solver.add(dist[i]==best(preds))
    need(budget.check(solver),"可达距离没有一致解")
    model=solver.model()
    ranks=[model.eval(x).as_long() for x in dist]
    need([i for i,r in enumerate(ranks) if r>=0]==s["reachable"],"正向闭包不一致")
    return dict(checked_rows=rows,legal_states=n,distances=ranks,complete=True)


def best(values):
    if not values:return z.IntVal(-1)
    out=values[0]
    for v in values[1:]:
        out=z.If(z.Or(out<0,z.And(v>=0,v<out)),v,out)
    return out


def worst(values):
    if not values:return z.IntVal(-1)
    out=values[0]
    for v in values[1:]:out=z.If(v>out,v,out)
    return z.If(z.Or(*[v<0 for v in values]),-1,out)


def game(s,goal,old,budget):
    """Solve three Bellman equations. -1 denotes no finite guarantee.
    A one-step tie breaker makes even a zero-time cycle strictly positive."""
    dom={"$":{k:list(dict.fromkeys(st[k] for st in s["states"])) for k in s["states"][0]}}
    target=core.compile_pred(goal["target"],dom,"$")
    where=core.compile_pred(goal["where"],dom,"$")
    live=s["reachable"]
    goals={i for i in live if target(s["states"][i])}
    roots=[i for i in live if where(s["states"][i])]
    need(set(roots)-goals,"目标没有非平凡的可达起点")
    costs=goal.get("durations")
    base=len(live)+1
    control=goal.get("control",[])
    rows=defaultdict(lambda:defaultdict(list))
    for r in s["matrix"]:
        if r["src"] in live:
            ctrl=tuple((k,s["contexts"][r["context"]][k]) for k in control)
            rows[r["src"]][r["op"],ctrl].append(r)
    modes=("possible","strategy","inevitable")
    solver=z.Solver()
    values={}
    selected={}
    for mode in modes:
        rank={i:z.Int(f"{mode}_{i}") for i in live}
        values[mode]=rank
        ceiling=(max(v[1] for v in costs.values())*base+1 if costs else 1)*len(live)
        for i in live:
            if i in goals:
                solver.add(rank[i]==0)
                continue
            # The encoded step cost is positive, even for zero elapsed time.
            # A repeatable self-loop defeats inevitability. A controller cannot
            # force progress with a command if any possible reply stays here.
            if mode=="inevitable" and any(i in r["targets"] for g in rows[i].values() for r in g):
                solver.add(rank[i]==-1)
                continue
            opts=[]
            for command,group in rows[i].items():
                if mode=="strategy" and any(not r["targets"] or i in r["targets"] for r in group):
                    continue
                replies=[]
                for r in group:
                    if not r["targets"]:continue
                    step=1+(base*costs[r["rules"][0]][0 if mode=="possible" else 1] if costs else 0)
                    for t in r["targets"]:
                        if mode=="possible" and t==i:continue
                        replies.append(z.If(rank[t]<0,-1,rank[t]+step))
                if mode=="strategy" and replies:
                    choice=worst(replies)
                    selected[i,command]=choice
                    opts.append(choice)
                else:
                    opts.extend(replies)
            solver.add(rank[i]>=-1,rank[i]<=ceiling,rank[i]==(worst(opts) if mode=="inevitable" else best(opts)))
    need(budget.check(solver),"策略与终止秩约束无一致解")
    solution=solver.model()
    ranks={mode:{str(i):solution.eval(x).as_long() for i,x in costs_by_state.items()}
           for mode,costs_by_state in values.items()}
    policy={}
    challenges={}
    for i in live:
        if i in goals:continue
        k=str(i)
        cost=ranks["strategy"][k]
        if cost>=0:
            cmd=next(cmd for cmd in rows[i] if (i,cmd) in selected and solution.eval(selected[i,cmd]).as_long()==cost)
            policy[k]=dict(op=cmd[0],choose=dict(cmd[1]),steps=cost%base if costs else cost)
            if costs:policy[k]["time"]=cost//base
        else:
            # One losing environmental reply for each proposed controllable action.
            replies=[]
            for (op,ctrl),group in rows[i].items():
                r=next(x for x in group if not x["targets"] or any(ranks["strategy"][str(t)]<0 for t in x["targets"]))
                bad=next((t for t in r["targets"] if ranks["strategy"][str(t)]<0),None)
                replies.append(dict(op=op,choose=dict(ctrl),context=s["contexts"][r["context"]],outcome=bad,
                                    decision=r["decision"]))
            challenges[k]=replies
    bounds={}
    for mode in modes:
        nums=[ranks[mode][str(i)] for i in roots]
        bounds[mode]=None if min(nums)<0 else max(nums)//(base if costs else 1)
    if costs:
        need(bounds==old["bounds"],"期限推演与 Z3 不一致")
    if goal["kind"]=="progress":
        p=old["progress"]
        for mode in modes:
            need({i for i in roots if ranks[mode][str(i)]<0}==set(p["failures"][mode]),"进度判定不一致")
        for i in live:
            expected=p["all_paths_bound"].get(str(i),-1)
            need(expected==ranks["inevitable"][str(i)],"任意执行最坏步数不一致")
    if goal["kind"]=="recover":
        need(set(old["no_return"])=={i for i in roots if ranks["possible"][str(i)]<0},"恢复范围不一致")
    return dict(roots=roots,targets=sorted(goals),ranks=ranks,policy=policy,counterstrategy=challenges,
                bounds=bounds,unit=goal.get("unit","步"),time_radix=base if costs else None,
                obstruction=old.get("progress",old).get("obstruction"))


def halt(s,budget):
    """All allowed steps count, even after a business milestone or on a zero-cost edge."""
    live=s["reachable"]
    edges=defaultdict(list)
    need(live,"没有可达的起点")
    for r in s["matrix"]:
        if r["src"] in live and r["decision"]=="allow":
            for t in r["targets"]:
                edges[r["src"]].append(dict(src=r["src"],op=r["op"],context=r["context"],dst=t))
    solver=z.Solver()
    rank={i:z.Int("halt_"+str(i)) for i in live}
    for i in live:
        nxt=[rank[e["dst"]] for e in edges[i]]
        step=worst([z.If(x<0,-1,x+1) for x in nxt]) if nxt else 0
        solver.add(rank[i]>=-1,rank[i]<len(live),rank[i]==step)
    need(budget.check(solver),"全流程终止约束不一致")
    sol=solver.model()
    cost={i:sol.eval(r).as_long() for i,r in rank.items()}
    begin=min(s["initial"],key=lambda i: (cost[i]!=-1,-cost[i],i))
    result=dict(all_stop=cost[begin]>=0,upper=cost[begin] if cost[begin]>=0 else None,
                ranks={str(i):v for i,v in cost.items()},terminal=[i for i in live if not edges[i]])
    seen={}
    path=[]
    state=begin
    while edges[state] and state not in seen:
        seen[state]=len(path)
        wanted=-1 if cost[state]<0 else cost[state]-1
        edge=next(e for e in edges[state] if cost[e["dst"]]==wanted)
        path.append(edge)
        state=edge["dst"]
    if state in seen:
        result.update(prefix=path[:seen[state]],cycle=path[seen[state]:])
    else:
        need(cost[begin]==len(path),"终止步数与见证不一致")
        result.update(longest=path)
    return result
