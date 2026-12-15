"""Independent typed Z3 encoding of bounded, known transitions. No explicit matrix input."""
def changes_in_balance(f,g,rules,s,t,ctx,expr,lim,z):
    """Prove a constant per-step change in total - count(...) on an over-approximation."""
    tree=g.get("target")
    if not (f["mode"]=="state" and isinstance(tree,list) and tree[0]=="gt"
            and isinstance(tree[1],str) and tree[1].startswith("$")
            and isinstance(tree[2],list) and tree[2][0]=="count"):
        return None
    field=tree[1][1:]
    def refs(x):
        if isinstance(x,list):
            for sub in x:yield from refs(sub)
        elif isinstance(x,str) and x.startswith(("$","@","^")):
            yield x
    terms=[(term,{r[1:] for r in refs(term)}) for term in tree[2][1:]]
    proof=z.Solver()
    cache={}
    deltas=[]
    for _,r in rules:
        lim.guard()
        writes=set(r["writes"])
        moved=[term for term,keys in terms if not keys.isdisjoint(writes)]
        if field not in writes and not moved:
            deltas.append(0)
            continue
        # Alpha-equivalent slices have the same proof. Types, constants, frames, and aliases matter.
        names={}
        def norm(v):
            if isinstance(v,list):return tuple(norm(x) for x in v)
            if isinstance(v,str) and v.startswith(("$","@","^")):
                k=v[1:]
                role="@" if v[0]=="@" else "$"
                num=names.setdefault((role,k),len(names))
                return (v[0],num,type(f["dom"][role][k][0]).__name__,role=="$" and k in writes)
            return (type(v).__name__,v)
        sig=norm([tree[1],r["when"],r["post"],moved])
        if sig not in cache:
            delta=t[field]-s[field]
            for term in moved:
                delta=delta+z.If(expr(term,s),1,0)-z.If(expr(term,t),1,0)
            proof.push()
            proof.add(expr(r["when"],s,ctx),expr(r["post"],s,ctx,t))
            for role,k in names:
                if role=="$" and k not in writes:
                    proof.add(t[k]==s[k])
            d=0
            if lim.check(proof,z):
                d=proof.model().eval(delta,model_completion=True).as_long()
                proof.add(delta!=d)
                if lim.check(proof,z):
                    proof.pop()
                    return None
            proof.pop()
            cache[sig]=d
        deltas.append(cache[sig])
    lim.stats.update(delta_classes=len(cache),positive_rules=sum(x>0 for x in deltas))
    return deltas


def lower_bound(m,rules,deltas,horizon,lim):
    """One-field abstraction. Dropping constraints can only add possible transitions."""
    def constants(tree,prefix):
        if isinstance(tree,list):
            if tree[0]=="and":
                for child in tree[1:]:
                    yield from constants(child,prefix)
            elif tree[0]=="eq":
                for a,b in (tree[1:],tree[1:][::-1]):
                    if isinstance(a,str) and a.startswith(prefix) and not isinstance(b,list) and not (
                            isinstance(b,str) and b.startswith(("$","^","@"))):
                        yield a[1:],b
        # All other guards and effects remain unconstrained here.
    pos={j for j,d in enumerate(deltas) if d>0}
    if not pos or not horizon:return 1,{}
    pre=[dict(constants(r["when"],"$")) for _,r in rules]
    post=[dict(constants(r["post"],"^")) for _,r in rules]
    init=dict(constants(m["initial"]["test"],"$"))
    pivots=set(init)
    for j in pos:pivots.intersection_update(pre[j])
    best=1
    cuts={}
    for field in sorted(pivots):
        lim.guard()
        dom=m["state"][field]
        if len(dom)>128: continue
        # Backward distances to a positive transition. Stuttering cannot shorten a path.
        dist={pre[j][field]:1 for j in pos}
        can=[]
        for j,(_,rule) in enumerate(rules):
            if field not in rule["writes"]:continue
            sources=(pre[j][field],) if field in pre[j] else dom
            dests=(post[j][field],) if field in post[j] else dom
            can.append((j,sources,dests))
        for length in range(2,min(len(dom)+1,horizon+1)):
            seen=set(dist)
            for j,sources,dests in can:
                if any(dist.get(t)==length-1 for t in dests):
                    for s in sources:
                        dist.setdefault(s,length)
            if len(dist)==len(seen):break
        need=dist.get(init[field],horizon+1)
        if need>best:
            best=need
            lim.stats.update(pivot=field,abstract_lower_bound=best)
        if best>horizon:break
        if need==best and need>1:
            # Only at this lower bound must a witness reduce distance every step.
            cuts={}
            for step in range(1,need):
                rank=need-step+1
                cuts[step]=[j for j,sources,dests in can if any(dist.get(t)==rank-1 for t in dests)
                            and any(dist.get(s)==rank for s in sources)]
            cuts[need]=sorted(pos)
            if need==horizon:break
    return best,cuts


def simultaneous_bound(m,g,rules,horizon,lim):
    """Necessary distances for conjunctions of named milestones, without using explicit search."""
    def assigned(tree,tag):
        if isinstance(tree,list) and tree[0]=="and":
            for part in tree[1:]:
                yield from assigned(part,tag)
        elif isinstance(tree,list) and tree[0]=="eq":
            for a,b in (tree[1:],tree[1:][::-1]):
                if isinstance(a,str) and a.startswith(tag) and not isinstance(b,list) and not (
                    isinstance(b,str) and b.startswith(("$","@","^"))):
                    yield a[1:],b
    if not isinstance(g["target"],list) or g["target"][0]!="and":return 0,{}
    target=dict(assigned(g["target"],"$"))
    init=dict(assigned(m["initial"]["test"],"$"))
    keys={k for k in target if k in init and init[k]!=target[k]}
    if len(keys)<2:return 0,{}
    writers={k:[] for k in keys}
    for j,(_,r) in enumerate(rules):
        changed=keys.intersection(r["writes"])
        if len(changed)>1:return 0,{}
        if not changed:continue
        key=next(iter(changed))
        domain=m["state"][key]
        if len(domain)>64:return 0,{}
        pre=dict(assigned(r["when"],"$"))
        post=dict(assigned(r["post"],"^"))
        old=[pre[key]] if key in pre else domain
        new=[post[key]] if key in post else domain
        writers[key].append((j,old,new))
    need=0
    available=set()
    distances={}
    for key in sorted(keys):
        lim.guard()
        dist={target[key]:0}
        for _ in range(len(m["state"][key])):
            changed=False
            for _,old,new in writers[key]:
                d=min((dist.get(v,horizon+1) for v in new),default=horizon+1)+1
                for u in old:
                    if d<dist.get(u,horizon+1):
                        dist[u]=d
                        changed=True
            if not changed:break
        distances[key]=dist.get(init[key],horizon+1)
        need+=distances[key]
        for j,old,new in writers[key]:
            if any(dist.get(u,horizon+1)==dist.get(v,horizon+1)+1 for u in old for v in new):
                available.add(j)
    # A step can advance at most one projection. Only at the exact sum of distances
    # is every step forced to reduce a projected distance.
    lim.stats.update(milestone_distances=distances,abstract_lower_bound=need)
    return need,{n:sorted(available) for n in range(1,min(need,horizon)+1)}


def language(z):
    strings={}
    def lit(v):
        if type(v) is bool: return z.BoolVal(v)
        if type(v) is str: v=strings.setdefault(v,len(strings))
        return z.IntVal(v)
    def variables(prefix,d):
        return {k:(z.Bool if type(vals[0]) is bool else z.Int)(prefix+str(i))
                for i,(k,vals) in enumerate(d.items())}
    def domain(vs,dom):
        constraints=[]
        for k,vals in dom.items():
            if type(vals[0]) is bool and len(vals)==2:continue
            if type(vals[0]) is int and max(vals)-min(vals)+1==len(vals):
                constraints.extend([vs[k]>=min(vals),vs[k]<=max(vals)])
            else:
                constraints.append(z.Or(*[vs[k]==lit(v) for v in vals]))
        return z.And(*constraints)
    def expr(tree,s,ctx=None,t=None):
        if not isinstance(tree,list):
            if isinstance(tree,str) and tree.startswith(("$","@","^")):
                return {"$":s,"@":ctx,"^":t}[tree[0]][tree[1:]]
            return lit(tree)
        op=tree[0]
        args=[expr(v,s,ctx,t) for v in tree[1:]]
        a=args[0]
        if op in ("eq","iff"):return a==args[1]
        if op=="ne":return a!=args[1]
        if op=="one_of":return z.Or(*[a==v for v in args[1:]])
        if op=="distinct":return z.Distinct(*args)
        if op=="and":return z.And(*args)
        if op=="or":return z.Or(*args)
        if op=="not":return z.Not(a)
        if op=="implies":return z.Implies(*args)
        if op=="count":return z.Sum(*[z.If(v,1,0) for v in args])
        if op=="add":return z.Sum(*args)
        if op=="sub":return a-args[1]
        if op=="lt":return a<args[1]
        if op=="le":return a<=args[1]
        if op=="gt":return a>args[1]
        if op=="ge":return a>=args[1]
        raise ValueError("unsupported expression "+op)
    return strings,lit,variables,domain,expr


def solve(m,f,lim,z):
    strings,lit,variables,domain,expr=language(z)
    def legal(s):
        return z.And(domain(s,m["state"]),*[expr(v["test"],s) for v in m["invariants"].values()])
    mode,g=f["mode"],f["g"]
    actors=sorted(f.get("plans",{}))
    def layer(i):
        tag=str(i)+"_"
        return dict(s=variables("state"+tag,m["state"]),ctx=variables("input"+tag,m["context"]),
                    branch=z.Int("branch"+tag),actor=z.Int("actor"+tag),
                    pc=[z.Int("pc"+tag+str(n)) for n in range(len(actors))],clock=z.Int("time"+tag))
    a,b=layer(0),layer(1)
    s,t,ctx,choice=a["s"],b["s"],a["ctx"],a["branch"]
    initial=[legal(s),expr(m["initial"]["test"],s)]
    if mode in ("window","deadline"):initial.append(expr(g["where"],s))
    if actors:initial.extend(pc==0 for pc in a["pc"])
    if mode=="deadline":initial.append(a["clock"]==0)
    transitions=[domain(ctx,m["context"]),legal(t)]
    options=[]
    rules=[]
    changes={v:[] for v in s}
    by_op={}
    denied=[]
    charges=[]
    for op,branches in m["operations"].items():
        lim.guard()
        by_op[op]=[]
        guards=[expr(r["when"],s,ctx) for r in branches]
        for n,r in enumerate(branches):
            if r["decision"]!="allow" and not (actors and r["decision"]=="deny"):continue
            test=choice==len(rules)
            rules.append((op,r))
            by_op[op].append(test)
            clauses=[test,guards[n],*[z.Not(other) for j,other in enumerate(guards) if j!=n]]
            if r["decision"]=="deny":
                denied.append(test)
            else:
                clauses.append(expr(r["post"],s,ctx,t))
                for field in r["writes"]:changes[field].append(test)
            options.append(z.And(*clauses))
            if mode=="deadline":
                charges.append(z.If(test,g["durations"][r["id"]][1],0))
    transitions.append(z.Or(*options))
    for field,enabled in changes.items():
        transitions.append(z.Or(t[field]==s[field],*enabled))
    zero=z.BoolVal(False)
    if mode=="window":
        zero=z.Not(expr(g["always"],s))
        routes=[]
        for j,actor in enumerate(actors):
            for pos,(op,context) in enumerate(f["plans"][actor]):
                routes.append(z.And(a["actor"]==j,a["pc"][j]==pos,z.Or(*by_op[op]),
                                    *[ctx[k]==lit(v) for k,v in context.items()]))
            transitions.append(b["pc"][j]==a["pc"][j]+z.If(a["actor"]==j,1,0))
        transitions.append(z.Or(*routes))
        last=z.And(*[b["pc"][i]==len(f["plans"][v]) for i,v in enumerate(actors)])
        hit=z.Or(z.Not(expr(g["always"],t)),z.And(last,z.Not(expr(g["finish"],t))),
                 z.Or(*denied) if g["require_accept"] else False)
    elif mode=="deadline":
        transitions.extend([z.Not(expr(g["target"],s)),b["clock"]==a["clock"]+z.Sum(*charges)])
        hit=b["clock"]>g["limit"]
    elif mode=="step":
        via=[v for op in g["via"] for v in by_op[op]]
        hit=z.And(z.Or(*via),expr(g["when"],s,ctx),expr(g["target"],t))
    else:
        zero=expr(g["target"],s)
        hit=expr(g["target"],t)
    deltas=changes_in_balance(f,g,rules,s,t,ctx,expr,lim,z)
    rel=z.And(*transitions)
    def params(x,y):
        return [*x["s"].values(),*y["s"].values(),*x["ctx"].values(),x["branch"],x["actor"],
                *x["pc"],*y["pc"],x["clock"],y["clock"]]
    base=params(a,b)
    layers=[a,b]
    def decode(model,n):
        def val(v):return model.eval(v,model_completion=True)
        inverse={v:k for k,v in strings.items()}
        def obj(vs,dom):
            def one(v,example):
                if type(example) is bool:return z.is_true(val(v))
                n=val(v).as_long()
                return inverse[n] if type(example) is str else n
            return {k:one(v,dom[k][0]) for k,v in vs.items()}
        steps=[]
        for j in range(n):
            x,y=layers[j:j+2]
            op,r=rules[val(x["branch"]).as_long()]
            e=dict(op=op,rule=r["id"],decision=r["decision"],context=obj(x["ctx"],m["context"]),
                   after=obj(y["s"],m["state"]))
            if actors:e["actor"]=actors[val(x["actor"]).as_long()]
            if mode=="deadline":e["elapsed"]=val(y["clock"]).as_long()
            steps.append(e)
        return dict(initial=obj(s,m["state"]),steps=steps)
    solver=z.Solver()
    solver.add(*initial)
    lim.built()
    if not lim.check(solver,z):lim.stop("empty initial scope")
    minimum,cuts=0,{}
    if deltas is not None:
        # At the first crossing, a positive change is necessary. If no rule can
        # increase the balance, the base case alone suffices at every depth.
        if not any(v>0 for v in deltas):
            solver.push()
            solver.add(zero)
            if lim.check(solver,z):return decode(solver.model(),0)
            lim.stats["inductive"]=True
            return None
        balance=expr(g["target"][1],s)-expr(g["target"][2],s)
        inc=[choice==i for i,d in enumerate(deltas) if d>0]
        # If the balance starts at zero and cannot decrease, the first
        # positive transition is exactly the first violation.
        solver.push()
        solver.add(balance!=0)
        starts_zero=not lim.check(solver,z)
        solver.pop()
        if starts_zero and min(deltas)>=0:
            zero=z.BoolVal(False)
            hit=z.Or(*inc)
            minimum,cuts=lower_bound(m,rules,deltas,f["depth"],lim)
            if minimum>f["depth"]:return None
        else:
            hit=z.And(hit,z.Or(*inc))
    elif mode=="state":
        minimum,cuts=simultaneous_bound(m,g,rules,f["depth"],lim)
        if minimum>f["depth"]:return None
        if cuts and minimum==f["depth"]:
            # Encode just the admissible branches, not a giant disjunction plus assumptions.
            selected=sorted(set().union(*cuts.values()))
            dynamic={key for i in selected for key in rules[i][1]["writes"]}
            lim.stats["encoded_branches"]=len(selected)
            keep=[domain(ctx,m["context"]),domain(t,{k:m["state"][k] for k in sorted(dynamic)}),
                  z.Or(*[options[i] for i in selected])]
            keep.extend(expr(v["test"],t) for v in m["invariants"].values())
            for k in s:
                writes=[choice==i for i in selected if k in rules[i][1]["writes"]]
                keep.append(z.Or(s[k]==t[k],*writes))
            rel=z.And(*keep)
    for n in range(f["depth"]+1):
        if n==0: condition=zero
        elif n==1:
            solver.add(rel)
            condition=hit
        else:
            layers.append(layer(n))
            mapping=list(zip(base,params(layers[n-1],layers[n])))
            solver.add(z.substitute(rel,*mapping))
            condition=z.substitute(hit,*mapping)
        lim.stats.update(depth=n,branches=len(rules))
        if n in cuts and minimum==f["depth"]:
            solver.add(z.Or(*[layers[n-1]["branch"]==j for j in cuts[n]]))
        if n<minimum or z.is_false(condition):continue
        solver.push()
        if n==minimum and minimum<f["depth"]:
            for step,values in cuts.items():
                solver.add(z.Or(*[layers[step-1]["branch"]==j for j in values]))
        solver.add(condition)
        if lim.check(solver,z):
            return decode(solver.model(),n)
        solver.pop()
    return None
