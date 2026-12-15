"""Exact finish-without-prerequisite check for monotone, AND-only completion DAGs."""
from collections import deque


def prepare(m,q):
    if m.get("schema")!="completion-dag-1" or set(q)!={"kind","finish","missing","omit"} or q["kind"]!="dependency":
        raise ValueError("DAG input or query")
    original=m["parents"]
    if not isinstance(original,dict) or not original or q["finish"] not in original or q["missing"] not in original:
        raise ValueError("unknown endpoint")
    parents={}
    for v,ps in original.items():
        if not isinstance(ps,list) or len(set(ps))!=len(ps) or any(a not in original for a in ps):
            raise ValueError("invalid or duplicate edge")
        parents[v]=set(ps)
    for a,b in q["omit"]:
        if a not in parents[b]:
            raise ValueError("cannot omit absent edge")
        parents[b].remove(a)
    children={v:[] for v in parents}
    for b,ps in parents.items():
        for a in ps:
            children[a].append(b)
    degree={v:len(ps) for v,ps in parents.items()}
    ready=deque(v for v,n in degree.items() if n==0)
    order=[]
    while ready:
        v=ready.popleft()
        order.append(v)
        for child in children[v]:
            degree[child]-=1
            if degree[child]==0:
                ready.append(child)
    if len(order)!=len(parents):
        raise ValueError("DAG contains a cycle")
    return parents,children,order


def solve(m,q,engine,limits,z=None):
    parents,children,order=prepare(m,q)
    finish,missing=q["finish"],q["missing"]
    metrics={"nodes":len(order),"edges":sum(map(len,parents.values()))}
    if engine=="explicit":
        # Prerequisite closure is the least legal finished set containing the endpoint.
        marked=set()
        todo=[finish]
        limits.built()
        while todo:
            v=todo.pop()
            if v not in marked:
                marked.add(v)
                todo.extend(parents[v])
        ok=missing not in marked
    else:
        # On a DAG the reverse recurrence has a unique solution. No closure is taken from Python.
        var={v:z.Bool(f"take_{i}") for i,v in enumerate(order)}
        formula=[]
        for v in order:
            right=True if v==finish else z.Or(*[var[n] for n in children[v]])
            formula.append(var[v]==right)
        solver=z.Solver()
        solver.add(*formula,z.Not(var[missing]))
        limits.built()
        ok=limits.check(solver,z)
        if ok:
            model=solver.model()
            marked={v for v in order if z.is_true(model.eval(var[v],model_completion=True))}
    result=dict(verdict="SAT" if ok else "UNSAT",scope="complete_dag",metrics=metrics)
    if ok:
        path=[v for v in order if v in marked]
        result.update(length=len(path),witness=path)
    return result


def replay(m,q,result):
    parents,_,_=prepare(m,q)
    seen=set()
    for v in result["witness"]:
        if v in seen or v not in parents or not parents[v]<=seen:
            raise ValueError("invalid topological witness")
        seen.add(v)
    if q["missing"] in seen or q["finish"] not in seen or len(seen)!=result["length"]:
        raise ValueError("witness misses goal")
    # Every selected non-final task must support another selected task.
    used=set().union(*(parents[v] for v in seen))
    if seen-{q["finish"]}!=used:
        raise ValueError("non-minimal schedule")
