"""Finite policy synthesis. State and event names are supplied concepts, never executable input."""
from collections import deque
import z3 as z
import spec_only as core
from spec_only import require as valid
from proof_base import need

DENY="deny"


def check_brief(b):
    core.keys(b,"name version inside outside initial states events effects sources rules obligations","derivation")
    if "derivation" in b:
        import stage_bridge
        stage_bridge.verify(b)
    valid(all(core.label(b[k]) for k in ("name","version","inside","outside")),"需要说明原话、范围和版本")
    for name in ("states","events","effects","sources"):
        d=b[name]
        valid(isinstance(d,dict) and all(k.isidentifier() for k in d),name+" 需要有效的名字")
    states=b["states"]
    valid(len(states)>1 and b["initial"] in states and b["events"] and b["sources"],"需要初态、其他阶段、事件与原始材料")
    for names in (states,b["effects"]):
        valid(all(map(core.label,names.values())) and len(set(names.values()))==len(names),"业务名称为空或重复")
    for k,v in b["sources"].items():
        core.keys(v,"kind text")
        valid(v["kind"] in ("user","contract","proposal") and core.label(v["text"]),"来源类别或原句错误")
    valid(any(v["kind"]!="proposal" for v in b["sources"].values()),"至少保留一句原始需求或独立契约")
    for e,v in b["events"].items():
        core.keys(v,"action question outcomes")
        valid(core.label(v["action"]) and core.label(v["question"]) and isinstance(v["outcomes"],dict)
              and v["outcomes"],"每个事件需要动作、口语问题和候选结果")
        labels=set()
        for code,row in v["outcomes"].items():
            core.keys(row,"text to","at emit")
            valid(code.isidentifier() and core.label(row["text"]) and row["text"] not in labels,
                  "结果必须有唯一可读名称")
            labels.add(row["text"])
            valid(row["to"] in states or row["to"]=="=","未知的目标阶段")
            at=row.get("at",list(states))
            valid(isinstance(at,list) and at and set(at)<=set(states),"适用阶段超出范围")
            emit=row.get("emit",[])
            valid(isinstance(emit,list) and len(emit)==len(set(emit)) and set(emit)<=set(b["effects"]),"未定义的外部效果")
            if code==DENY:valid(row["to"]=="=" and not emit,"拒绝不得改变状态或产生效果")
        valid(all(any(s in x.get("at",states) for x in v["outcomes"].values()) for s in states),
              e+" 有未列候选的阶段，显式给出拒绝或其他结果")
    valid(isinstance(b["rules"],list) and isinstance(b["obligations"],list),"规则与目标必须为数组")
    for row in b["rules"]:
        core.keys(row,"at on result source")
        valid(row["at"] in states and row["on"] in b["events"] and row["source"] in b["sources"]
              and row["result"] in b["events"][row["on"]]["outcomes"],"已知规则的引用无效")
    for row in b["obligations"]:
        core.keys(row,"kind value source")
        valid(row["kind"] in ("reach","avoid","once") and row["source"] in b["sources"]
              and row["value"] in b["effects" if row["kind"]=="once" else "states"],"业务义务无效")


def target(b,s,e,k):
    t=b["events"][e]["outcomes"][k]["to"]
    return s if t=="=" else t


def effects(b,e,k):
    return b["events"][e]["outcomes"][k].get("emit",[])


def walk(b,table):
    """Concrete BFS for an entire deterministic candidate, including actions that do not move."""
    paths={b["initial"]:[]}
    todo=deque(paths)
    while todo:
        s=todo.popleft()
        for e in b["events"]:
            k=table[s+"."+e]
            t=target(b,s,e,k)
            if t not in paths:
                paths[t]=paths[s]+[[s,e,k]]
                todo.append(t)
    return paths


def repeat(b,table,fx):
    todo=deque([(b["initial"],False,[])])
    visited=set()
    while todo:
        s,seen,path=todo.popleft()
        if (s,seen) in visited:continue
        visited.add((s,seen))
        for e in b["events"]:
            k=table[s+"."+e]
            if k==DENY:continue
            steps=path+[[s,e,k]]
            emit=fx in effects(b,e,k)
            if seen and emit:return steps
            todo.append((target(b,s,e,k),seen or emit,steps))
    return None


def obligations(b,answers):
    return b["obligations"]+[dict(kind="once",value=k,source="answer") for k in answers["once"]]


class Space:
    def __init__(self,b,answers,budget):
        check_brief(b)
        self.b,self.answers,self.budget=b,answers,budget
        self.solver=z.Solver()
        self.choices={}
        self.options={}
        self.transitions=[]
        self.given=[]
        self.hard=[]
        self.width=1
        states=b["states"]
        self.live={s:z.Bool("live_"+str(i)) for i,s in enumerate(states)}
        dist={s:z.Int("dist_"+str(i)) for i,s in enumerate(states)}
        incoming={s:[] for s in states}
        for s in states:
            budget.left()
            for e,event in b["events"].items():
                cell=s+"."+e
                c=self.choices[cell]=z.Int("choice_"+str(len(self.choices)))
                opts=self.options[cell]=[k for k,r in event["outcomes"].items() if s in r.get("at",states)]
                self.width*=len(opts)
                self.hard.extend([c>=0,c<len(opts)])
                for i,k in enumerate(opts):
                    if k==DENY:continue
                    t=target(b,s,e,k)
                    enable=c==i
                    self.transitions.append((s,e,k,t,enable))
                    if t!=s:
                        self.hard.append(z.Implies(z.And(self.live[s],enable),self.live[t]))
                        incoming[t].append(z.And(self.live[s],enable,dist[s]<dist[t]))
        # Closure plus a strictly earlier parent excludes disconnected cycles.
        for s in states:
            self.hard.extend([dist[s]>=0,dist[s]<len(states)])
            if s==b["initial"]:self.hard.extend([self.live[s],dist[s]==0])
            else:self.hard.append(z.Implies(self.live[s],z.Or(*incoming[s])))
        for row in b["rules"]:
            cell=row["at"]+"."+row["on"]
            self.add(row,self.equal(cell,row["result"]))
        self.monitors={}
        for row in obligations(b,answers):
            key=row["value"]
            if row["kind"]=="once":
                self.add(row,z.Not(self.monitor(key)))
            else:
                self.add(row,self.live[key] if row["kind"]=="reach" else z.Not(self.live[key]))
        for cell,row in answers["picks"].items():
            valid(cell in self.options and row["choice"] in self.options[cell],"回答不属于这个问题")
            self.add(dict(cell=cell,**row),self.equal(cell,row["choice"]))
        self.solver.add(*self.hard)
        for k,(row,term) in enumerate(self.given):
            self.solver.assert_and_track(term,z.Bool("assumption_"+str(k)))

    def equal(self,cell,k):
        return (self.choices[cell]==self.options[cell].index(k)) if k in self.options[cell] else z.BoolVal(False)

    def add(self,reason,term):
        self.given.append((reason,term))

    def monitor(self,fx):
        """Existence of two emits on the same path. Saturate at 2. No arbitrary depth bound."""
        if fx in self.monitors:return self.monitors[fx]
        # Only paths after the first effect need a second reachability layer.
        idx=len(self.monitors)
        seen={s:z.Bool(f"saw_{idx}_{i}") for i,s in enumerate(self.live)}
        depth={s:z.Int(f"level_{idx}_{i}") for i,s in enumerate(self.live)}
        parents={s:[] for s in self.live}
        twice=[]
        clauses=[]
        for s,e,k,t,on in self.transitions:
            if fx in effects(self.b,e,k):
                parents[t].append(z.And(on,self.live[s]))
                twice.append(z.And(on,seen[s]))
                clauses.append(z.Implies(z.And(on,self.live[s]),seen[t]))
            elif t!=s:
                parents[t].append(z.And(on,seen[s],depth[s]<depth[t]))
                clauses.append(z.Implies(z.And(on,seen[s]),seen[t]))
        for s in self.live:
            clauses.extend([depth[s]>=0,depth[s]<len(self.live),z.Implies(seen[s],z.Or(*parents[s]))])
        self.hard.extend(clauses)
        self.solver.add(*clauses)
        self.monitors[fx]=z.Or(*twice)
        return self.monitors[fx]

    def conflict(self):
        if self.budget.check(self.solver):return None
        core_ids=sorted(int(str(k).split("_")[-1]) for k in self.solver.unsat_core())
        for i in list(core_ids):
            t=z.Solver()
            t.add(*self.hard,*[self.given[j][1] for j in core_ids if j!=i])
            if not self.budget.check(t):core_ids.remove(i)
        return [self.given[i][0] for i in core_ids]

    def witness(self,*conditions):
        self.solver.push()
        try:
            self.solver.add(*conditions)
            if not self.budget.check(self.solver):return None
            model=self.solver.model()
            table={key:self.options[key][model.eval(v).as_long()] for key,v in self.choices.items()}
            live=walk(self.b,table)
            need(set(live)=={s for s,x in self.live.items() if z.is_true(model.eval(x))},"候选可达闭包不符")
            for row in obligations(self.b,self.answers):
                v=row["value"]
                ok=not repeat(self.b,table,v) if row["kind"]=="once" else (v in live)==(row["kind"]=="reach")
                need(ok,"原始业务义务无法在候选中重放")
            return table
        finally:self.solver.pop()


    def order_example(self,s,e,f):
        """Ask if two initially enabled events can yield different visible outcomes in opposite orders."""
        def then(a,b):
            result=[]
            for k in self.options[s+"."+a]:
                if k==DENY:continue
                t=target(self.b,s,a,k)
                for v in self.options[t+"."+b]:
                    outcome=(target(self.b,t,b,v),tuple(sorted([(a,k),(b,v)])))
                    result.append((outcome,z.And(self.equal(s+"."+a,k),self.equal(t+"."+b,v))))
            return result
        first,second=then(e,f),then(f,e)
        if not first or not second:return None
        need(len(first)*len(second)<=20000,"同一事件的候选过多，请缩小场景再查交错")
        diff=[z.And(x,y) for a,x in first for b,y in second if a!=b]
        if not diff:return None
        world=self.witness(self.live[s],z.Or(*diff))
        if world is None:return None
        def route(a,b):
            k=world[s+"."+a]
            t=target(self.b,s,a,k)
            return [[s,a,k],[t,b,world[t+"."+b]]]
        return dict(prefix=walk(self.b,world)[s],first=route(e,f),second=route(f,e),world=world)

    def lost_goals(self,keep):
        """Existential policy and a closed region not containing a desired state."""
        examples=[]
        b=self.b
        wanted=sorted({g["value"] for g in b["obligations"] if g["kind"]=="reach"})
        for j,t in enumerate(wanted):
            region={s:z.Bool(f"lost_{j}_{i}") for i,s in enumerate(self.live)}
            closed=[z.Not(region[t])]
            for s,e,k,to,on in self.transitions:
                if s!=to:closed.append(z.Implies(z.And(region[s],on),region[to]))
            for s in self.live:
                if s in (b["initial"],t):continue
                world=self.witness(self.live[s],region[s],*closed)
                if world is None:continue
                paths=walk(b,world)
                nodes={s}
                work=[s]
                while work:
                    v=work.pop()
                    for e in b["events"]:
                        u=target(b,v,e,world[v+"."+e])
                        if u not in nodes:
                            nodes.add(u)
                            work.append(u)
                need(t not in nodes,"候选仍然有恢复路径")
                examples.append(dict(at=s,goal=t,steps=paths[s],region=sorted(nodes),candidate=keep(world)))
        return examples

    def screen_pauses(self,held,questions,limit=128):
        """Every offered answer must preserve *all joint* projected decisions.

        Call on a satisfiable space, with held cells on common reachable paths.
        Enumerate only distinct projections, never the complete transition tables.
        Return a concrete lost combination as evidence for each blocked question.
        """
        keys=sorted(held)
        free=[q for q in questions if q["id"] not in held]
        valid(keys and set(keys)<={q["id"] for q in questions},"暂缓事项缺少共同的办理路径")
        vectors=[]
        solver=self.solver
        solver.push()
        try:
            while self.budget.check(solver):
                need(len(vectors)<limit,"暂缓答案的联合取值过多")
                model=solver.model()
                row={k:self.options[k][model.eval(self.choices[k]).as_long()] for k in keys}
                vectors.append(row)
                solver.add(z.Or(*[z.Not(self.equal(k,v)) for k,v in row.items()]))
        finally:
            solver.pop()
        need(vectors,"未找到可保留的暂缓取值")
        blocked={}
        for row in vectors:
            solver.push()
            try:
                solver.add(*[self.equal(k,v) for k,v in row.items()])
                for q in free:
                    key=q["id"]
                    if key in blocked:continue
                    for option in q["options"]:
                        solver.push()
                        try:
                            solver.add(self.equal(key,option))
                            if not self.budget.check(solver):
                                blocked[key]=dict(answer=option,lost=row)
                                break
                        finally:
                            solver.pop()
            finally:
                solver.pop()
        return dict(holds=keys,count=len(vectors),blocked=blocked)

    def solve(self):
        b=self.b
        why=self.conflict()
        if why is not None:return dict(status="conflict",conflict=why)
        # Every such prefix is executable in every remaining candidate. Stop at the first disagreement.
        initial=b["initial"]
        paths={initial:[]}
        queue=deque([initial])
        fixed={}
        split=[]
        eliminated={}
        witnesses={}
        def keep(table):
            live=walk(b,table)
            visible={k:v for k,v in table.items() if k.split(".")[0] in live}
            key=core.digest(visible)
            witnesses[key]=visible
            return key
        anchor=self.witness()
        keep(anchor)
        while queue:
            s=queue.popleft()
            for e,v in b["events"].items():
                key=s+"."+e
                feasible={}
                opts=self.options[key]
                for k in opts:
                    t=anchor if anchor[key]==k else self.witness(self.equal(key,k))
                    if t is None:
                        eliminated.setdefault(key,[]).append(k)
                    else:feasible[k]=keep(t)
                need(feasible,"同一前缀没有候选结果")
                if len(feasible)>1:
                    split.append(dict(id=key,prefix=paths[s],at=s,event=e,options=feasible))
                else:
                    k=fixed[key]=next(iter(feasible))
                    to=target(b,s,e,k)
                    if to not in paths:
                        paths[to]=paths[s]+[[s,e,k]]
                        queue.append(to)
        # Candidate-specific paths are never mistaken for shared prefixes.
        risks=[]
        for fx in b["effects"]:
            world=self.witness(self.monitor(fx))
            if world is None:continue
            trace=repeat(b,world,fx)
            need(trace is not None,"未能重放同一次办理内的重复效果")
            risks.append(dict(effect=fx,steps=trace,candidate=keep(world)))
        orders=[]
        from itertools import combinations
        for s in b["states"]:
            for e,f in combinations(b["events"],2):
                self.budget.left()
                w=self.order_example(s,e,f)
                if w:
                    w["candidate"]=keep(w.pop("world"))
                    orders.append(w)
        lost=self.lost_goals(keep)
        # Give priority to a concrete repeated effect, then to a loss of a path to the goal.
        risk_cells={s+"."+e for r in risks for s,e,k in r["steps"]}
        order_cells={s+"."+e for r in orders for tr in ("first","second") for s,e,k in r[tr]}
        lost_cells={s+"."+e for r in lost for s,e,k in r["steps"]}
        def priority(q):
            cell=q["id"]
            return (cell not in risk_cells,cell not in lost_cells,cell not in order_cells,len(q["prefix"]),-len(q["options"]),cell)
        split.sort(key=priority)
        qids={v["id"] for v in split}
        pending=set(self.answers["deferred"])
        stale=set(self.answers["picks"])-set(fixed)
        leftovers=set(self.choices)-qids-set(fixed)
        latent=set()
        for s in set(b["states"])-set(paths):
            if self.witness(self.live[s]) is not None:latent.add(s)
        need(split or not latent,"未找到覆盖所有可达差异的共同前缀")
        different_path={s for s in sorted(latent) if self.witness(z.Not(self.live[s])) is None}
        status="ask" if split else "review"
        if self.answers["other"]:status="revise"
        return dict(status=status,raw_combinations=str(self.width),shared_paths=paths,
                    conditional_states=sorted(latent-different_path),different_path=sorted(different_path),
                    impossible_states=sorted(set(b["states"])-set(paths)-latent),
                    unanswered_outside_prefix=sorted(leftovers),fixed=fixed,eliminated=eliminated,
                    questions=split,deferred=sorted(qids&pending),stale_picks=sorted(stale),
                    repeats=risks,lost_goals=lost,order_changes=orders,witnesses=witnesses)
