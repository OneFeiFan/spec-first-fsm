"""Exact one-resource product certificates. Every compression premise is checked."""
from collections import defaultdict, deque
from math import prod
import z3 as z
from proof_base import need
from symbolic import language
import spec_only as core


def refs(v):
    if isinstance(v,list):
        for child in v:
            yield from refs(child)
    elif isinstance(v,str) and v.startswith(("$","^","@")):
        yield v[1:]


def shape(m,field,counter,token,ops,init):
    # Only the field names and externally recorded branch IDs may differ.
    def norm(v):
        if isinstance(v,list):
            return [norm(w) for w in v]
        if isinstance(v,str) and v.startswith(("$","^")):
            return [v[0],(field,counter,token).index(v[1:])]
        return v
    schema=[]
    for op in ops:
        rows=[]
        for r in m["operations"][op]:
            rows.append([r["decision"],norm(r["when"]),norm(r.get("post")),
                         sorted((field,counter,token).index(k) for k in r.get("writes",[])),
                         r.get("effect","change"),r.get("many",False)])
        schema.append(rows)
    return core.digest([m["state"][field],init[field],schema])


def table(m,field,counter,token,ops,budget):
    """For all integer counter values prove local guards and a unique affine increment."""
    phases=m["state"][field]
    strings,lit,variables,domain,expr=language(z)
    dom={k:m["state"][k] for k in (field,token,counter)}
    y=variables("y_",dom)
    a=z.Int("credit")
    labels=[]
    solver=z.Solver()
    for phase in phases:
        for used in (False,True):
            budget.left()
            x={field:lit(phase),token:lit(used),counter:a}
            for j,op in enumerate(ops):
                group=m["operations"][op]
                guards=[z.simplify(expr(r["when"],x)) for r in group]
                need(all(z.is_true(v) or z.is_false(v) for v in guards),"保护条件依赖全局计数，不能按局部分解")
                hits=[k for k,v in enumerate(guards) if z.is_true(v)]
                need(len(hits)==1,op+" 的局部许可不唯一，或有空缺")
                idx=hits[0]
                r=group[idx]
                need(r["decision"]!="open",op+" 尚无明确授权决定")
                item=dict(stage=phase,used=used,op=j,rule=idx,decision=r["decision"])
                if r["decision"]=="allow":
                    formula=z.And(domain(y,{field:phases,token:[False,True]}),expr(r["post"],x,{},y),
                                  *[x[k]==y[k] for k in dom if k not in r["writes"]])
                    solver.push()
                    solver.add(formula)
                    need(budget.check(solver),op+" 没有局部后继")
                    sol=solver.model()
                    dest={i:v for v,i in strings.items()}[sol.eval(y[field],model_completion=True).as_long()]
                    after=z.is_true(sol.eval(y[token],model_completion=True))
                    delta=sol.eval(y[counter]-a,model_completion=True).as_long()
                    solver.pop()
                    exact=z.And(y[field]==lit(dest),y[token]==after,y[counter]==a+delta)
                    solver.push()
                    solver.add(z.Xor(formula,exact))
                    need(not budget.check(solver),op+" 不能证明结果唯一且计数增量固定")
                    solver.pop()
                    changed=(phase!=dest or used!=after or delta!=0)
                    need(r.get("effect","change") in (("change","either") if changed else ("same","either")),
                         op+" 声明的变化不符")
                    need(not used or after,"此分解只支持不可恢复的一次性资源")
                    item.update(target=dest,next_used=after,delta=delta)
                labels.append(item)
    return labels


def local_closure(phases,init,rows):
    # A local path starting with the full resource can determine both ledger and ownership.
    reached={init:dict(spent=0,credit=0,path=[])}
    queue=deque([init])
    while queue:
        p=queue.popleft()
        here=reached[p]
        for e in rows:
            if e["stage"]!=p or e["decision"]!="allow" or e["used"]!=bool(here["spent"]):
                continue
            t=e["target"]
            data=dict(spent=int(e["next_used"]),credit=here["credit"]+e["delta"],path=here["path"]+[e["op"]])
            if t in reached:
                need(all(reached[t][k]==data[k] for k in ("spent","credit")),"同一阶段的资源或计数贡献有歧义")
            else:
                reached[t]=data
                queue.append(t)
    need(set(phases)==set(reached),"有阶段只能依赖外部资源消耗才能到达，需改用完整矩阵")
    # With a consumed external resource, any allowed step must still be a local step.
    solo={(e["stage"],e["op"],e["target"],e["delta"]) for e in rows if
          e["decision"]=="allow" and int(e["used"])==reached[e["stage"]]["spent"]}
    for e in rows:
        p=e["stage"]
        if e["decision"]!="allow" or reached[p]["spent"]>int(e["used"]):continue
        t=e["target"]
        need((p,e["op"],t,e["delta"]) in solo,"外部占用会增加新行为，原分解不足")
        need(reached[t]["spent"]-reached[p]["spent"]==int(e["next_used"])-int(e["used"])
             and reached[t]["credit"]-reached[p]["credit"]==e["delta"],"归纳保持失败")
    return reached


def variants(cert):
    for field,info in cert["parts"].items():
        yield field,cert["types"][info["type"]]


def model_parts(m,profile,budget):
    counter,token=profile["counter"],profile["token"]
    state=m["state"]
    need(not m["context"] and not m["invariants"] and not m.get("small"),
         "可分解模式只接受无额外不变量、空上下文、完整域。其他模型用矩阵模式")
    need(counter!=token and len(state)>2 and set(state[token])=={False,True}
         and type(state[token][0]) is bool and type(state[counter][0]) is int,"全局字段类型不符")
    fields=[k for k in state if k not in (counter,token)]
    need(all(type(state[k][0]) is str for k in fields),"局部阶段必须为字符串枚举")
    strings,lit,variables,domain,expr=language(z)
    x=variables("s_",state)
    solver=z.Solver()
    solver.add(domain(x,state),expr(m["initial"]["test"],x))
    need(budget.check(solver),"没有合法初态")
    model=solver.model()
    decode={i:t for t,i in strings.items()}
    initial={field:decode[model.eval(x[field]).as_long()] for field in fields}
    initial.update({counter:0,token:False})
    solver.add(z.Or(*[x[k]!=lit(v) for k,v in initial.items()]))
    need(not budget.check(solver),"初态必须唯一，计数为零且未占用资源")
    grouped={k:[] for k in fields}
    for op,rs in m["operations"].items():
        names=set()
        for r in rs:
            names.update(refs(r["when"]))
            names.update(refs(r.get("post")))
            names.update(r.get("writes",[]))
        names-={counter,token}
        need(len(names)==1,"操作必须且只能涉及一个局部对象 · "+op)
        grouped[next(iter(names))].append(op)
    cert=dict(initial=initial,counter=counter,token=token,parts={},types={})
    for field,ops in grouped.items():
        budget.left()
        need(ops,field+" 没有独立操作")
        kind=shape(m,field,counter,token,ops,initial)
        if kind not in cert["types"]:
            edges=table(m,field,counter,token,ops,budget)
            nodes=local_closure(state[field],initial[field],edges)
            cert["types"][kind]=dict(nodes=nodes,rows=edges,example=field)
        cert["parts"][field]=dict(type=kind,ops=ops)
    # Exact extrema of a sum under capacity 1. Each factor has an unspent initial state.
    counts=[1,0]
    low=[0,None]
    high=[0,None]
    for field,kind in variants(cert):
        by=[[v["credit"] for v in kind["nodes"].values() if v["spent"]==j] for j in (0,1)]
        free,spent=map(len,by)
        counts=[counts[0]*free,counts[1]*free+counts[0]*spent]
        def advance(old,fn):
            a=[old[1]+fn(by[0])] if old[1] is not None else []
            if by[1]:a.append(old[0]+fn(by[1]))
            return [old[0]+fn(by[0]),fn(a) if a else None]
        low,high=advance(low,min),advance(high,max)
    minimum=min(v for v in low if v is not None)
    maximum=max(v for v in high if v is not None)
    need(min(state[counter])<=minimum<=maximum<=max(state[counter]) and
         len(state[counter])==max(state[counter])-min(state[counter])+1,"有效后继可能溢出计数域")
    # Every local state and each permitted assignment of the single token can be constructed:
    # perform the unspent paths first, then the sole spending path.
    cert.update(states=sum(counts),by_resource=counts,requests=sum(counts)*len(m["operations"]),
                credit_range=[minimum,maximum],raw_states=prod(map(len,state.values())))
    holders=sum(any(v["spent"] for v in t["nodes"].values()) for _,t in variants(cert))
    for field,t in variants(cert):
        own=any(v["spent"] for v in t["nodes"].values())
        external=holders>int(own)
        if "external" in t:need(t["external"]==external,"资源条件不能合并")
        t["external"]=external
        live={(e["op"],e["rule"]) for e in t["rows"] if applicable(t,e)}
        for j,op in enumerate(grouped[field]):
            for rid,r in enumerate(m["operations"][op]):
                need((j,rid) in live,"完整可达域缺乏分支见证 · "+r["id"])
    return cert


def applicable(t,e):
    own=t["nodes"][e["stage"]]["spent"]
    return int(e["used"])==own or (not own and e["used"] and t["external"])


def reachable(cert,s):
    total=used=0
    for field,t in variants(cert):
        node=t["nodes"].get(s.get(field))
        if node is None:return False
        used+=node["spent"]
        total+=node["credit"]
    return used<=1 and bool(used)==s[cert["token"]] and total==s[cert["counter"]]


def lookup(cert,field,stage,used,op):
    entry=cert["parts"][field]
    t=cert["types"][entry["type"]]
    j=entry["ops"].index(op)
    return next(r for r in t["rows"] if r["stage"]==stage and r["used"]==used and r["op"]==j)


def effect(cert,s,field,r):
    if r["decision"]=="deny":return s.copy()
    return {**s,field:r["target"],cert["token"]:r["next_used"],
            cert["counter"]:s[cert["counter"]]+r["delta"]}

def execute(cert,m,ops):
    s=cert["initial"].copy()
    owners={o:k for k,v in cert["parts"].items() for o in v["ops"]}
    steps=[]
    for op in ops:
        k=owners[op]
        r=lookup(cert,k,s[k],s[cert["token"]],op)
        need(r["decision"]=="allow","证据包含拒绝步骤")
        t=effect(cert,s,k,r)
        original=m["operations"][op][r["rule"]]
        steps.append(dict(op=op,rule=original["id"],set={f:t[f] for f in t if t[f]!=s[f]}))
        s=t
    need(reachable(cert,s),"路径离开闭包")
    return dict(length=len(steps),steps=steps,end=s)


def select_state(m,cert,tree,budget,terminal=False):
    """Solve a predicate over the exact product and minimize the number of real commands."""
    strings,lit,variables,domain,expr=language(z)
    parts=list(variants(cert))
    fields={k:m["state"][k] for k,t in parts}
    x=variables("s_",fields)
    solver=z.Solver()
    solver.add(domain(x,fields))
    spent=[]
    credits=[]
    weighted=[]
    tests={}
    for k,t in parts:
        for p,v in t["nodes"].items():
            cond=tests[k,p]=x[k]==lit(p)
            if v["spent"]:spent.append(cond)
            if v["credit"]:credits.append(z.If(cond,v["credit"],0))
            if v["path"]:weighted.append((cond,len(v["path"])))
    if spent:solver.add(z.PbLe([(b,1) for b in spent],1))
    x[cert["token"]]=z.Or(*spent)
    x[cert["counter"]]=z.Sum(*credits) if credits else z.IntVal(0)
    if terminal:
        for k,t in parts:
            solver.add(z.Not(z.Or(*[z.And(tests[k,e["stage"]],x[cert["token"]]==e["used"])
                         for e in t["rows"] if e["decision"]=="allow"])))
    # Group terms locally only when every counted predicate references one component.
    # This preserves the integer sum and avoids expanding a global cardinality comparison.
    if (isinstance(tree,list) and tree[0]=="gt" and tree[1]=="$"+cert["counter"]
        and isinstance(tree[2],list) and tree[2][0]=="count" and
        all(len(set(refs(v)))==1 and set(refs(v))<=set(fields) for v in tree[2][1:])):
        grouped=defaultdict(list)
        for term in tree[2][1:]:
            grouped[next(refs(term))].append(core.compile_pred(term,{"$":fields},"$"))
        diff=[]
        for k,t in parts:
            for p,v in t["nodes"].items():
                d=v["credit"]-sum(test({k:p}) for test in grouped[k])
                if d:diff.append(z.If(tests[k,p],d,0))
        solver.add(z.Sum(*diff)>0 if diff else z.BoolVal(False))
    else:
        solver.add(expr(tree,x))
    if not budget.check(solver):return None
    inverse={v:k for k,v in strings.items()}
    def candidate():
        sol=solver.model()
        return {k:inverse[sol.eval(x[k],model_completion=True).as_long()] for k,t in parts}
    def length(a):
        return sum(len(t["nodes"][a[k]]["path"]) for k,t in parts)
    selected=candidate()
    lo,hi=0,length(selected)
    while lo<hi:
        n=(lo+hi)//2
        solver.push()
        solver.add(z.PbLe(weighted,n))
        if budget.check(solver):
            selected=candidate()
            hi=length(selected)
        else:lo=n+1
        solver.pop()
    sequence=[]
    for used in (0,1):
        for k,t in parts:
            node=t["nodes"][selected[k]]
            if node["spent"]==used:
                sequence.extend(cert["parts"][k]["ops"][j] for j in node["path"])
    w=execute(cert,m,sequence)
    need(w["length"]==hi and core.compile_pred(tree,{"$":m["state"]},"$")(w["end"]),"最小见证回放失败")
    if terminal:
        state=w["end"]
        for k,t in parts:
            need(not any(r["stage"]==state[k] and r["used"]==state[cert["token"]] and
                         r["decision"]=="allow" for r in t["rows"]),"反证没有落在终止状态")
    return w


def lasso(cert,m,accepted,budget):
    """Construct a real loop, using the proved inclusion of external moves in solo moves."""
    for t in cert["types"].values():
        k=t["example"]
        ops=cert["parts"][k]["ops"]
        adj=defaultdict(list)
        for e in t["rows"]:
            here=t["nodes"][e["stage"]]
            if e["decision"]=="allow" and e["used"]==bool(here["spent"]) and e["used"]==e["next_used"]:
                adj[e["stage"]].append((ops[e["op"]],e["target"]))
        for start,node in t["nodes"].items():
            budget.left()
            todo=deque([(start,[])])
            seen={start}
            while todo:
                stage,path=todo.popleft()
                for op,target in adj[stage]:
                    if target==start:
                        prefix=[ops[j] for j in node["path"]]
                        w=execute(cert,m,prefix+path+[op])
                        state=cert["initial"].copy()
                        entry=state.copy() if not prefix else None
                        missed=True
                        for i,step in enumerate(w["steps"],1):
                            state.update(step["set"])
                            if i==len(prefix):entry=state.copy()
                            if all(state[a] in accepted for a in cert["parts"]):missed=False
                        need(entry==w["end"],"局部循环未还原全部字段，无法作为反例")
                        w.update(loop_start=len(prefix),misses_goal=missed)
                        return w
                    if target not in seen:
                        todo.append((target,path+[op]))
                        seen.add(target)
    return None


def progress(cert,accepted,budget,m):
    """Synthesize a choice to make progress and a separate ranking for *every* step."""
    types=cert["types"]
    assign=defaultdict(int)
    for info in cert["parts"].values():assign[info["type"]]+=1
    initial={k:cert["initial"][v["example"]] for k,v in types.items()}
    union=set().union(*(set(t["nodes"]) for t in types.values()))
    need(accepted and set(accepted)<=union,"存在未知目标阶段")
    for kind,t in types.items():
        need(set(accepted)&set(t["nodes"]),"有对象类型缺少目标阶段")
        need(initial[kind] not in accepted,"收尾义务起点已经在目标中")
    proof={}
    for mode in ("strategy","inevitable"):
        opt=z.Optimize()
        bonus=z.Int("unused_resource_bonus")
        opt.add(bonus>=0)
        value={}
        options={}
        for j,(kind,t) in enumerate(types.items()):
            r={p:z.Int(f"rank_{j}_{i}") for i,p in enumerate(t["nodes"])}
            value[kind]=r
            for p in r:
                opt.add(r[p]>=int(p not in accepted))
                if mode=="strategy" and p in accepted:
                    opt.add(r[p]==0)
                for used in (False,True):
                    rows=[e for e in t["rows"] if applicable(t,e) and e["used"]==used and e["stage"]==p]
                    if not rows:continue
                    moves=[e for e in rows if e["decision"]=="allow"]
                    if p not in accepted:
                        need(moves,"存在未达目标的局部停滞。请使用完整矩阵或提供组合反例")
                    conds=[]
                    for e in moves:
                        change=int(e["next_used"])-int(used)
                        cond=r[p]+bonus*change>r[e["target"]]
                        if mode=="inevitable":
                            opt.add(cond)
                        elif p not in accepted:
                            conds.append((e["op"],cond))
                    if conds:
                        opt.add(z.Or(*[v for _,v in conds]))
                        options[kind,p,used]=conds
        bound=bonus+z.Sum(*[assign[k]*r[initial[k]] for k,r in value.items()])
        opt.minimize(bound)
        opt.minimize(z.Sum(*[v for r in value.values() for v in r.values()]))
        if not budget.check(opt):
            if mode=="inevitable":
                w=lasso(cert,m,accepted,budget)
                if w:
                    proof[mode]=dict(upper=None,loop=w)
                    return proof
            need(False,"无法构造下降秩，不能推断一定终止或断言存在循环")
        solution=opt.model()
        ranks={k:{p:solution.eval(v).as_long() for p,v in r.items()} for k,r in value.items()}
        chosen=[]
        for (kind,p,u),actions in options.items():
            j=next(j for j,c in actions if z.is_true(solution.eval(c)))
            chosen.append(dict(type=kind,stage=p,used=u,op_index=j))
        b=solution.eval(bonus).as_long()
        # Independent integer replay of every certificate inequality.
        for k,t in types.items():
            for e in t["rows"]:
                if not applicable(t,e) or e["decision"]!="allow":continue
                if mode=="strategy" and not any(v==dict(type=k,stage=e["stage"],used=e["used"],op_index=e["op"])
                                               for v in chosen):continue
                need(ranks[k][e["stage"]]+b*(int(e["next_used"])-int(e["used"]))>
                     ranks[k][e["target"]],"秩证书检查不通过")
        proof[mode]=dict(ranks=ranks,bonus=b,policy=chosen,upper=solution.eval(bound).as_long())
    return proof


def policy_path(m,cert,objective,game):
    policy={(a["type"],a["stage"],a["used"]):a["op_index"] for a in game["strategy"]["policy"]}
    s=cert["initial"].copy()
    seq=[]
    while True:
        k=next((k for k in cert["parts"] if s[k] not in objective["accept"]),None)
        if k is None:break
        x=cert["parts"][k]
        used=s[cert["token"]]
        op=x["ops"][policy[x["type"],s[k],used]]
        e=lookup(cert,k,s[k],used,op)
        need(e["decision"]=="allow","策略要求被拒绝的动作")
        s=effect(cert,s,k,e)
        seq.append(op)
        need(len(seq)<=game["strategy"]["upper"],"策略路径超过证书上界")
    return execute(cert,m,seq)


def longest_example(cert,m,accepted,info):
    """Try a maximal rank-tight execution. Equality of witness and bound proves sharpness."""
    seq=[]
    s=cert["initial"].copy()
    while len(seq)<info["upper"] and any(s[k] not in accepted for k in cert["parts"]):
        u=s[cert["token"]]
        found=None
        for k,t in variants(cert):
            r=info["ranks"][cert["parts"][k]["type"]]
            choices=[v for v in t["rows"] if v["stage"]==s[k] and v["used"]==u and
                     v["decision"]=="allow" and r[s[k]]+info["bonus"]*(int(v["next_used"])-int(u))==r[v["target"]]+1]
            if choices:
                found=(k,max(choices,key=lambda v:int(v["next_used"])))
                break
        if not found:return None
        k,e=found
        seq.append(cert["parts"][k]["ops"][e["op"]])
        s=effect(cert,s,k,e)
    if len(seq)==info["upper"] and all(s[k] in accepted for k in cert["parts"]):
        return execute(cert,m,seq)
    return None


def prove(m,profile,budget):
    core.keys(profile,"counter token basis assumed protocol objectives require")
    need(core.label(profile["basis"]) and core.label(profile["protocol"]) and
         type(profile["assumed"]) is bool and set(profile["require"])=={"strategy","inevitable"},
         "缺少收尾目标、依据或调度协议")
    need(isinstance(profile["objectives"],dict) and profile["objectives"],"无收尾承诺")
    cert=model_parts(m,profile,budget)
    findings={}
    issues=[]
    if profile["assumed"]:issues.append("附加收尾契约尚待确认")
    for k,g in m["goals"].items():
        need(g["kind"] in ("reach","avoid"),"大域分解支持可达与禁止状态，其他目标需矩阵证明")
        if g["kind"]=="avoid":
            _,_,variables,domain,expr=language(z)
            raw=variables("arbitrary_",m["state"])
            problem=z.Solver()
            problem.add(domain(raw,m["state"]),expr(g["target"],raw))
            if not budget.check(problem):
                issues.append(k+" 禁止目标在原始值域为空，复核条件")
        w=select_state(m,cert,g["target"],budget)
        ok=(w is None)==(g["kind"]=="avoid")
        if not ok:issues.append(k+" 违反原始业务目标")
        findings[k]=dict(kind=g["kind"],ok=ok,witness=w)
    games={}
    for k,objective in profile["objectives"].items():
        core.keys(objective,"text accept")
        accepted=objective["accept"]
        need(isinstance(accepted,list) and core.label(objective["text"]),"目标阶段或原句无效")
        game=progress(cert,accepted,budget,m)
        game["strategy"]["example"]=policy_path(m,cert,objective,game)
        if game["inevitable"].get("loop"):
            issues.append(k+" 存在无限获准执行，无法满足附约中的全流程终止要求")
        else:
            game["inevitable"]["tight"]=longest_example(cert,m,accepted,game["inevitable"])
        games[k]=game
    return dict(closure=cert,goals=findings,games=games,issues=issues)


def query_state(m,proof,tree,budget):
    """Distinguish an achievable stable milestone from a necessary final outcome."""
    cert=proof["closure"]
    core.compile_pred(tree,{"$":m["state"]},"$")
    w=select_state(m,cert,tree,budget)
    out=dict(witness=w,possible=w is not None,strategy_from_initial=w is not None)
    if not w:
        out.update(inevitable_from_initial=False)
        return out
    # To refute eventuality with a terminal witness, the entire prefix must miss the goal.
    no=select_state(m,cert,["not",tree],budget,True)
    if no:
        fn=core.compile_pred(tree,{"$":m["state"]},"$")
        state=cert["initial"].copy()
        missed=not fn(state)
        for e in no["steps"]:
            state.update(e["set"])
            missed=missed and not fn(state)
        if missed:
            out.update(inevitable_from_initial=False,terminal_counterexample=no)
    elif any(game["inevitable"]["upper"] is not None for game in proof["games"].values()):
        # All maximal executions terminate by the certified strict all-step rank.
        out.update(inevitable_from_initial=True)
    return out
