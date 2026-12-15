"""Direct explicit search and replay on v3 JSON. No application code is loaded."""
from collections import deque
import itertools
import math
import sys

from __main__ import module

core=module("spec_only")


def parse(m,q):
    initial,inv,actions,goals,_=core.prepare(m)
    d=q["depth"]
    core.require(type(d) is int and 0<=d<=256,"depth must be in [0,256]")
    domains={"$":m["state"],"^":m["state"],"@":m["context"]}
    mode=q["kind"]
    if mode=="goal":
        core.keys(q,"kind id depth")
        g=m["goals"][q["id"]]
        mode=g["kind"]
        if mode in ("avoid","reach"):
            mode="state"
        elif mode=="forbid":
            mode="step"
        elif mode not in ("deadline","window"):
            raise ValueError("use a precise state/step query for this goal")
    elif mode=="state":
        core.keys(q,"kind depth target")
        g=q
    elif mode=="step":
        core.keys(q,"kind depth target via when")
        core.require(isinstance(q["via"],list) and q["via"] and set(q["via"])<=set(actions),"unknown operation")
        g=q
    else:
        raise ValueError("unknown bounded query type")
    pred=lambda x:core.compile_pred(x,domains,"$")
    f=dict(mode=mode,depth=d,g=g,init=initial,inv=inv,actions=actions,dom=domains)
    if mode=="window":
        f.update(plans=core.plan_steps(g,actions,domains),safety=pred(g["always"]),
                 finish=pred(g["finish"]),where=pred(g["where"]))
        core.require(d==sum(map(len,f["plans"].values())),"window depth must equal the full plan length")
    else:
        f["target"]=pred(g["target"])
    if mode=="deadline":
        f["where"]=pred(g["where"])
    if mode=="step":
        f["guard"]=core.compile_pred(g["when"],domains,"$@")
    return f


def valid(f,s):
    return all(fn(s) for fn in f["inv"].values())


def starts(f,s):
    return valid(f,s) and f["init"](s) and ("where" not in f or f["where"](s))


def hit(f,s,t,op,ctx,elapsed,denied,depth):
    kind,g=f["mode"],f["g"]
    if kind=="window":
        return (denied and g["require_accept"]) or not f["safety"](t) or (depth==f["depth"] and not f["finish"](t))
    if kind=="deadline":
        return elapsed>g["limit"]
    if kind=="step":
        return op in g["via"] and f["guard"](s,ctx) and f["target"](t)
    return f["target"](t)


def only_branch(f,s,op,ctx):
    chosen=None
    for r,guard,post in f["actions"][op]:
        if guard(s,ctx):
            if chosen is not None: return None
            chosen=(r,post)
    return chosen


def in_domain(state,domains):
    return set(state)==set(domains) and all(type(state[k]) is type(v[0]) and state[k] in v for k,v in domains.items())


def replay(m,q,result):
    f=parse(m,q)
    witness=result["witness"]
    s=witness["initial"]
    core.require(in_domain(s,m["state"]) and starts(f,s),"wrong start")
    progress={a:0 for a in f.get("plans",{})}
    elapsed=0
    found=hit(f,s,s,None,None,0,False,0)
    for depth,e in enumerate(witness["steps"],1):
        core.require(not found and depth<=f["depth"],"extra witness steps")
        op,ctx,t=e["op"],e["context"],e["after"]
        core.require(in_domain(ctx,m["context"]) and in_domain(t,m["state"]) and valid(f,t),"outside model")
        if progress:
            actor=e["actor"]
            core.require(f["plans"][actor][progress[actor]]==(op,ctx),"out-of-order plan")
            progress[actor]+=1
        choice=only_branch(f,s,op,ctx)
        core.require(choice is not None,"unknown or overlapping edge")
        r,post=choice
        denied=r["decision"]=="deny"
        core.require(r["id"]==e["rule"] and r["decision"]==e["decision"],"wrong branch")
        if denied:
            core.require(progress and s==t,"invalid denial")
        else:
            core.require(r["decision"]=="allow" and post(s,ctx,t)
                         and all(s[k]==t[k] for k in s if k not in r["writes"]),"invalid effect")
        if f["mode"]=="deadline":
            core.require(not f["target"](s),"clock continued after success")
            elapsed+=f["g"]["durations"][r["id"]][1]
            core.require(elapsed==e["elapsed"],"wrong time")
        found=hit(f,s,t,op,ctx,elapsed,denied,depth)
        s=t
    core.require(found and len(witness["steps"])==result["length"],"witness misses requested property")


def restrict(expr,prefix,domains,s=None,ctx=None):
    # Only propagate unit assignments in conjunctions. Always recheck the complete predicate.
    known={}
    def visit(v):
        if isinstance(v,str) and v.startswith(prefix):
            known[v[1:]]=True
        if not isinstance(v,list):
            return
        if v[0]=="and":
            for sub in v[1:]:visit(sub)
        if v[0]=="not" and isinstance(v[1],str) and v[1].startswith(prefix):
            known[v[1][1:]]=False
        if v[0]=="eq":
            for left,right in ((v[1],v[2]),(v[2],v[1])):
                if not isinstance(left,str) or not left.startswith(prefix):
                    continue
                if isinstance(right,list):
                    if s is None or len(right)!=3 or right[0] not in ("add","sub"):
                        continue
                    a,b=right[1:]
                    if not (isinstance(a,str) and a.startswith("$") and type(b) is int):
                        continue
                    right=s[a[1:]]+(b if right[0]=="add" else -b)
                if isinstance(right,str) and right.startswith(("$","@","^")):
                    if right.startswith("^") or s is None:continue
                    right=(s if right.startswith("$") else ctx)[right[1:]]
                known[left[1:]]=right
    visit(expr)
    return {k:([known[k]] if known[k] in vals else []) if k in known else vals for k,vals in domains.items()}


def product(d,lim):
    if math.prod(map(len,d.values()))>max(100000,lim.cap*5):
        lim.stop("unfactored finite domain")
    for vs in itertools.product(*d.values()):
        lim.tick()
        yield dict(zip(d,vs))


def explicit(m,f,lim):
    keys=list(m["state"])
    plans=f.get("plans",{})
    actors=sorted(plans)
    general=[]
    if not actors:
        for ctx in product(m["context"],lim):
            if len(general)+len(m["operations"])>lim.cap*4: lim.stop("input alphabet")
            general.extend((op,ctx,None) for op in m["operations"])
    init=restrict(m["initial"]["test"],"$",m["state"])
    stats=lim.stats
    stats.update(states=0,edges=0,requests=0,expanded=0)
    lim.built()
    parent={}
    queue=deque()
    def key(s,offsets,elapsed):
        return (tuple(s[k] for k in keys),offsets,elapsed)
    def add(s,offsets,elapsed,d,prev):
        k=key(s,offsets,elapsed)
        if k in parent:return
        if len(parent)>=lim.cap:lim.stop("state cap")
        parent[k]=prev
        queue.append((s,k,d))
        stats["states"]+=1
    def witness(k,last=None):
        path=[] if last is None else [last]
        while parent[k] is not None:
            k,e=parent[k]
            path.append(e)
        return dict(initial=dict(zip(keys,k[0])),steps=path[::-1])
    for s in product(init,lim):
        if starts(f,s):
            if hit(f,s,s,None,None,0,False,0):
                return dict(initial=s,steps=[])
            add(s,(0,)*len(actors),0,0,None)
    if not queue:lim.stop("empty initial scope")
    while queue:
        s,k,d=queue.popleft()
        if d==f["depth"]:continue
        if f["mode"]=="deadline" and f["target"](s):continue
        stats["expanded"]+=1
        opts=general
        if actors:
            opts=[(*plans[a][k[1][j]],j) for j,a in enumerate(actors) if k[1][j]<len(plans[a])]
        for op,ctx,j in opts:
            lim.tick()
            stats["requests"]+=1
            chosen=only_branch(f,s,op,ctx)
            if chosen is None:continue
            r,post=chosen
            denied=r["decision"]=="deny"
            if r["decision"]!="allow" and not (actors and denied):continue
            if denied:
                candidates=[{}]
            else:
                vals={v:m["state"][v] for v in r["writes"]}
                candidates=product(restrict(r["post"],"^",vals,s,ctx),lim)
            for write in candidates:
                t={**s,**write}
                if not denied and (not post(s,ctx,t) or not valid(f,t)): continue
                stats["edges"]+=1
                e=dict(op=op,context=ctx,rule=r["id"],decision=r["decision"],after=t)
                offsets,elapsed=k[1:]
                if actors:
                    offsets=offsets[:j]+(offsets[j]+1,)+offsets[j+1:]
                    e["actor"]=actors[j]
                if f["mode"]=="deadline":
                    elapsed+=f["g"]["durations"][r["id"]][1]
                    e["elapsed"]=elapsed
                if hit(f,s,t,op,ctx,elapsed,denied,d+1):
                    return witness(k,e)
                if d+1<f["depth"]: add(t,offsets,elapsed,d+1,(k,e))
    return None


def solve(m,q,engine,lim,z=None):
    f=parse(m,q)
    if engine=="explicit":
        w=explicit(m,f,lim)
    else:
        w=module("symbolic").solve(m,f,lim,z)
    result=dict(scope="known_prefix_"+str(f["depth"]),query=f["mode"],metrics=lim.stats,
                verdict="SAT" if w is not None else "UNSAT")
    if w is not None:
        result.update(witness=w,length=len(w["steps"]))
    return result
