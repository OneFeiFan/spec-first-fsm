"""Finite axiom diagnostics over the original state and operation relations."""
from collections import defaultdict
import z3 as z
import spec_only as core
from symbolic import language
from proof_base import need


def fields(tree):
    if isinstance(tree,list):
        for v in tree[1:]:
            yield from fields(v)
    elif isinstance(tree,str) and tree.startswith("$"):
        yield tree[1:]


def blocks(graph):
    """Strong components, dependency first. One-way dependencies are not cycles."""
    stack=[]
    active=set()
    index={}
    low={}
    result=[]
    def visit(v):
        low[v]=index[v]=len(index)
        stack.append(v)
        active.add(v)
        for x in sorted(graph[v]):
            if x not in index:
                visit(x)
                low[v]=min(low[v],low[x])
            elif x in active:
                low[v]=min(low[v],index[x])
        if low[v]==index[v]:
            group=[]
            while True:
                x=stack.pop()
                active.remove(x)
                group.append(x)
                if x==v:break
            result.append(sorted(group))
    for v in sorted(graph):
        if v not in index:visit(v)
    return result


def schema(m,spec):
    if spec is None:return {},{},{}
    core.keys(spec,"basis assumed","definitions cases milestones relations steps")
    core.require(core.label(spec["basis"]) and type(spec["assumed"]) is bool,"独立依据或确认状态无效")
    rels=spec.get("relations",[])
    core.require(isinstance(rels,list) and set(rels)<=set(m["invariants"]),"对称关系需要引用公理编号")
    definitions,cases,milestones=(spec.get(n,{}) for n in ("definitions","cases","milestones"))
    core.require(all(isinstance(v,dict) for v in (definitions,cases,milestones)) and
                 (definitions or cases or milestones or rels or spec.get("steps")),"审查文件须列出定义、预期或里程碑")
    steps=spec.get("steps",{})
    core.require(isinstance(steps,dict) and not set(steps)&set(cases),"动作预期编号不能与状态预期重叠")
    for k,v in steps.items():
        core.keys(v,"text op when decision"+(" post" if v.get("decision")=="allow" else ""))
        core.require(core.label(k) and core.label(v["text"]) and v["op"] in m["operations"] and
                     v["decision"] in ("allow","deny"),"独立动作预期格式无效")
        domain={"$":m["state"],"^":m["state"],"@":m["context"]}
        core.compile_pred(v["when"],domain,"$@")
        if "post" in v:core.compile_pred(v["post"],domain,"$@^")
    for field,k in definitions.items():
        core.require(field in m["state"] and k in m["invariants"] and k not in rels,"未声明的定义字段或约束")
        f=m["invariants"][k]["test"]
        core.require(isinstance(f,list) and f[0] in ("eq","iff") and f[1]=="$"+field,
                     k+" 左侧必须是对应的定义字段")
    for k,v in cases.items():
        core.keys(v,"text kind test")
        core.require(core.label(k) and core.label(v["text"]) and v["kind"] in ("legal","initial","reachable"),
                     "业务预期须声明存在某种合法、初始或可达状态")
        core.compile_pred(v["test"],{"$":m["state"]},"$")
    for k,tree in milestones.items():
        core.require(core.label(k),"里程碑需要名称")
        core.compile_pred(tree,{"$":m["state"]},"$")
    return definitions,cases,milestones


class Audit:
    def __init__(self,m,spec,budget,out):
        self.m,self.budget,self.out=m,budget,out
        self.relations=(spec or {}).get("relations",[])
        self.steps=(spec or {}).get("steps",{})
        out["steps"]={}
        self.defs,self.cases,self.milestones=schema(m,spec)
        self.strings,self.lit,self.var,self.domain,self.expr=language(z)
        self.dom=m["state"]
        self.x=self.var("ax_",self.dom)
        self.base=self.domain(self.x,self.dom)
        self.rules={k:self.expr(r["test"],self.x) for k,r in m["invariants"].items()}
        self.initial=self.expr(m["initial"]["test"],self.x)
        self.legal=z.And(self.base,*self.rules.values())
        out.update(complete=False,issues=[],definitions=[],invariants={},cases={},goals={},
                   filtered=[],prerequisites=[],by_source={k:r["from"] for k,r in m["invariants"].items()})
        if spec and spec["assumed"]:out["issues"].append("独立审查依据尚未确认")

    def sat(self,*args):
        solver=z.Solver()
        solver.add(*args)
        if self.budget.check(solver):return solver.model()
        return None

    def decode(self,model,vec=None,dom=None):
        if vec is None:vec=self.x
        if dom is None:dom=self.dom
        strings={v:k for k,v in self.strings.items()}
        state={}
        for k,v in vec.items():
            a=model.eval(v,model_completion=True)
            t=type(dom[k][0])
            state[k]=z.is_true(a) if t is bool else strings[a.as_long()] if t is str else a.as_long()
        return state

    def witness(self,*args):
        sol=self.sat(*args)
        return self.decode(sol) if sol is not None else None

    def explain(self,condition,omit=()):
        """A deletion-minimal conflict and one inclusion-minimal relaxation, relative to condition."""
        fixed=z.And(self.base,condition)
        if self.sat(fixed) is None:return dict(status="empty_in_domain",core=[],repair=None)
        rules={k:f for k,f in self.rules.items() if k not in omit}
        trial=z.Solver()
        trial.add(fixed)
        names={}
        for i,(k,f) in enumerate(rules.items()):
            tag=z.Bool("mark_"+str(i))
            names[str(tag)]=k
            trial.assert_and_track(f,tag)
        if self.budget.check(trial):return dict(status="possible",example=self.decode(trial.model()))
        subset=sorted(names[str(t)] for t in trial.unsat_core())
        for k in list(subset):
            if self.sat(fixed,*(rules[q] for q in subset if q!=k)) is None:subset.remove(k)
        kept=[]
        remove=[]
        for k in sorted(rules):
            if self.sat(fixed,*kept,rules[k]) is None:remove.append(k)
            else:kept.append(rules[k])
        w=self.witness(fixed,*kept)
        need(w is not None and subset,"冲突或放宽方案复核失败")
        return dict(status="excluded",core=subset,repair=dict(relax=remove,example=w))

    def definitions(self):
        """Check each component for every input. Later constraints cannot select a fixed point."""
        inv=self.m["invariants"]
        oriented=defaultdict(list)
        for k,r in inv.items():
            if k in self.relations:continue
            f=r["test"]
            if (isinstance(f,list) and f[0] in ("eq","iff") and isinstance(f[1],str)
                and f[1].startswith("$")):oriented[f[1][1:]].append(k)
        inferred={x:v[0] for x,v in oriented.items() if len(v)==1}
        mapping={**inferred,**self.defs}
        graph={x:set(fields(inv[k]["test"][2]))&set(mapping) for x,k in mapping.items()}
        self.out["orientation_choices"]={x:ks for x,ks in oriented.items() if len(ks)>1 and x not in self.defs}
        signed={k:graph[k]&set(self.defs) for k in self.defs}
        groups=blocks(signed)+[g for g in blocks(graph) if not set(g)<=set(signed)]
        for group in groups:
            cyclic=len(group)>1 or group[0] in graph[group[0]]
            if not cyclic and not any(k in self.defs for k in group):continue
            declared=all(f in self.defs for f in group)
            deps=set()
            # Only explicitly oriented upstream equations may constrain the free inputs.
            if declared:
                def ancestors(v):
                    for a in graph[v]:
                        if a in self.defs and a not in group and a not in deps:
                            deps.add(a)
                            ancestors(a)
                for v in group:ancestors(v)

            terms=[self.rules[mapping[f]] for f in group]
            body=z.And(*terms)
            outside=sorted(set().union(*(set(fields(inv[mapping[k]]["test"])) for k in [*group,*deps]))-set(group))
            pre=z.And(self.base,*(self.rules[mapping[k]] for k in sorted(deps)))
            local={k:self.dom[k] for k in group}
            outputs={k:self.x[k] for k in group}
            alt=self.var("alternate_",local)
            # Domain guards inside the quantifier are essential for integer-coded enums.
            exists=z.Exists(list(outputs.values()),z.And(self.domain(outputs,local),body))
            none=self.sat(pre,z.Not(exists))
            swap=[(outputs[k],alt[k]) for k in group]
            many=self.sat(pre,body,self.domain(alt,local),z.substitute(body,*swap),
                          z.Or(*[a!=b for a,b in swap]))
            def project(solution,keys):
                data=self.decode(solution)
                return {k:data[k] for k in keys}
            row=dict(fields=group,rules=[mapping[f] for f in group],cyclic=cyclic,declared=declared,
                     inputs=outside,upstream=[mapping[f] for f in sorted(deps)])
            if none is not None:row["no_solution"]=project(none,outside)
            if many is not None:
                row["multiple"]=dict(inputs=project(many,outside),
                    first=project(many,group),second=self.decode(many,alt,local))
            row["input_exists"]=self.sat(pre) is not None
            row["total_unique"]=row["input_exists"] and none is None and many is None
            self.out["definitions"].append(row)
            if declared and not row["total_unique"]:
                self.out["issues"].append("定义无解、多解或无输入 · "+", ".join(group))
            elif not declared and cyclic and not row["total_unique"]:
                self.out["issues"].append("循环等式需确认定义方向或关系语义 · "+", ".join(group))

    def static(self):
        self.definitions()
        o=self.out
        init=o["initial"]={}
        init["raw"]=self.witness(self.base,self.initial)
        init["legal"]=self.witness(self.legal,self.initial)
        o["consistent"]=self.witness(self.legal) is not None
        if not o["consistent"]:
            o["contradiction"]=self.explain(z.BoolVal(True))
            o["issues"].append("公理不能同时成立 · "+", ".join(o["contradiction"]["core"]))
        for k,f in self.rules.items():
            if not o["consistent"]:break
            other=z.And(self.base,*(v for j,v in self.rules.items() if j!=k))
            w=self.witness(other,z.Not(f))
            if w is not None:
                o["invariants"][k]=dict(kind="independent",without=w)
            else:
                why=self.explain(z.Not(f),{k})
                kind="tautology" if why["status"]=="empty_in_domain" else "implied"
                o["invariants"][k]=dict(kind=kind,by=why["core"])
                o["issues"].append(k+" 在声明域内恒真或可由其他公理推出，需核对重复约束")
        if init["legal"] is None:
            init["conflict"]=self.explain(self.initial)
            o["issues"].append("不存在同时满足初始条件及全部公理的状态")
        if self.rules and init["raw"] is not None:
            w=self.witness(self.base,self.initial,z.Not(self.legal))
            if w is not None:
                init.update(filtered=w,violates=self.fails(w))
                o["issues"].append("初始条件允许被公理过滤的组合 · "+", ".join(init["violates"]))
        for k,v in self.cases.items():
            cond=self.expr(v["test"],self.x)
            if v["kind"]=="initial":cond=z.And(cond,self.initial)
            result=self.explain(cond)
            result.update(kind=v["kind"],text=v["text"])
            o["cases"][k]=result
            if result["status"]!="possible":
                o["issues"].append(k+" 要保留的业务情形在原始条件或公理层被排除")
        if o["consistent"]:
            for k,g in self.m["goals"].items():
                if g["kind"] not in ("reach","avoid","progress","recover","deadline","entry"):continue
                predicate=self.expr(g["target"],self.x)
                data=self.explain(predicate)
                o["goals"][k]=data
                if data["status"]=="excluded" and g["kind"]=="avoid":
                    data["proof"]="requires_raw_induction"
                elif data["status"]!="possible":
                    o["issues"].append(k+" 目标在原始域或公理层为空")
        return init["legal"] is not None

    def fails(self,state):
        return [k for k,r in self.m["invariants"].items()
                if not core.compile_pred(r["test"],{"$":self.dom},"$")(state)]

    def filtered(self,s,parents):
        """Never restrict the *new* state by an invariant before looking for bad alternatives."""
        o=self.out
        m=self.m
        o["allow_branches_checked"]=0
        if not self.rules:return
        contexts=m["context"]
        y=self.var("next_",self.dom)
        inputs=self.var("env_",contexts)
        base=z.And(self.legal,self.domain(y,self.dom),self.domain(inputs,contexts),
                   z.Not(z.And(*[self.expr(item["test"],y) for item in m["invariants"].values()])))
        live=z.Or(*[z.And(*[self.x[k]==self.lit(v) for k,v in s["states"][i].items()]) for i in s["reachable"]])
        index={core.canonical(v):i for i,v in enumerate(s["states"])}
        lookup={(r["src"],r["context"],r["op"]):r for r in s["matrix"]}
        for op,rules in m["operations"].items():
            for r in rules:
                if r["decision"]!="allow":continue
                self.budget.left()
                o["allow_branches_checked"]+=1
                formula=z.And(base,self.expr(r["when"],self.x,inputs),self.expr(r["post"],self.x,inputs,y),
                      *[self.x[k]==y[k] for k in self.x if k not in r["writes"]])
                bad=self.sat(formula,live)
                reachable=bad is not None
                if not reachable:bad=self.sat(formula)
                if bad is None:continue
                src=self.decode(bad)
                target=self.decode(bad,y)
                ctx=self.decode(bad,inputs,contexts)
                i=index[core.canonical(src)]
                j=s["contexts"].index(ctx)
                row=lookup[i,j,op]
                failed=self.fails(target)
                syntax={"$":self.dom,"^":self.dom,"@":contexts}
                need(failed and not self.fails(src) and
                     core.compile_pred(r["when"],syntax,"$@")(src,ctx) and
                     core.compile_pred(r["post"],syntax,"$@^")(src,ctx,target) and
                     all(src[k]==target[k] for k in self.dom if k not in r["writes"]),
                     "过滤前后继无法按原始规则重放")
                item=dict(op=op,rule=r["id"],source=src,context=ctx,after=target,violates=failed,
                          reachable=reachable,overlap=len(row["rules"])!=1,
                          kept=[s["states"][t] for t in row["targets"][:2]],
                          prefix=core.trace(parents,i) if reachable else None)
                item["bad_goals"]=[k for k,g in m["goals"].items() if g["kind"]=="avoid" and
                                     core.compile_pred(g["target"],syntax,"$")(target)]
                o["filtered"].append(item)
                where="可达前态" if reachable else "仅在不可达的合法前态"
                o["issues"].append(f"{r['id']} 从{where}产生被过滤的结果 · "+", ".join(failed))

    def requests(self,s,parents):
        """An independently required decision must hold for every matching reachable request."""
        if not self.steps:return
        m=self.m
        dom={"$":self.dom,"^":self.dom,"@":m["context"]}
        for k,g in self.steps.items():
            self.budget.left()
            before=core.compile_pred(g["when"],dom,"$@")
            after=core.compile_pred(g["post"],dom,"$@^") if "post" in g else None
            item=self.out["steps"][k]=dict(text=g["text"],op=g["op"],expected=g["decision"],
                                            legal=0,reachable=0,failures=0)
            for row in s["matrix"]:
                if row["op"]!=g["op"]:continue
                i=row["src"]
                src=s["states"][i]
                ctx=s["contexts"][row["context"]]
                if not before(src,ctx):continue
                item["legal"]+=1
                if i not in parents:continue
                item["reachable"]+=1
                targets=[s["states"][j] for j in row["targets"]]
                wrong=next((t for t in targets if after and not after(src,ctx,t)),None)
                if row["decision"]!=g["decision"] or (after and (not targets or wrong is not None)):
                    item["failures"]+=1
                    if "example" not in item:
                        item["example"]=dict(before=src,context=ctx,decision=row["decision"],after=wrong,
                                             rules=row["rules"],prefix=core.trace(parents,i))
            if not item["reachable"]:
                item["status"]="unreachable" if item["legal"] else "no_legal_input"
                self.out["issues"].append(k+" 没有可达请求可核实该承诺")
            elif item["failures"]:
                item["status"]="violated"
                self.out["issues"].append(k+" 实际许可或后继不符合独立业务要求")
            else:item["status"]="holds"

    def progress_graph(self,s):
        # A necessary predecessor must hold before EVERY false -> true edge, across all inputs.
        # Empty edge sets never count as proof of a dependency.
        marked=self.milestones or {k:"$"+k for k,v in self.dom.items() if type(v[0]) is bool}
        if not marked:return
        bystate=[]
        tests={k:core.compile_pred(tree,{"$":self.dom},"$") for k,tree in marked.items()}
        for state in s["states"]:bystate.append({k for k,fn in tests.items() if fn(state)})
        counts=defaultdict(int)
        deps={}
        for r in s["matrix"]:
            if r["decision"]!="allow":continue
            before=bystate[r["src"]]
            for t in r["targets"]:
                for k in bystate[t]-before:
                    counts[k]+=1
                    if k not in deps:deps[k]=before.copy()
                    else:deps[k]&=before
        seeds=set().union(*(bystate[i] for i in s["initial"]))
        graph={k:deps.get(k,set()) for k in marked}
        for group in blocks(graph):
            if len(group)<2:continue
            closed=not seeds.intersection(group)
            self.out["prerequisites"].append(dict(members=group,requires={k:sorted(graph[k]&set(group)) for k in group},
                producers={k:counts[k] for k in group},initial_seed=sorted(seeds.intersection(group)),blocked=closed))
            if closed:need(not any(bystate[i]&set(group) for i in s["reachable"]),"前置循环与可达记录矛盾")
        self.out["no_producer"]=sorted(set(marked)-set(counts)-seeds)

    def finish(self,s=None,product=None):
        o=self.out
        if s is not None:
            adj=defaultdict(list)
            for row in s["matrix"]:
                for t in row["targets"]:
                    adj[row["src"]].append((t,dict(src=row["src"],dst=t,op=row["op"],context=row["context"],
                                                   rule=row["rules"][0])))
            parents=core.explore(s["initial"],adj)
            need(set(parents)==set(s["reachable"]),"可达记录不符")
            self.filtered(s,parents)
            self.requests(s,parents)
            self.progress_graph(s)
        else:
            need(not self.steps and not self.milestones,"精确分解不覆盖额外动作或里程碑依赖，请用联合矩阵")
        for k,q in self.cases.items():
            result=o["cases"][k]
            if result["status"]!="possible" or q["kind"]!="reachable":continue
            if product is not None:
                from proof_product import select_state
                witness=select_state(self.m,product["closure"],q["test"],self.budget)
            else:
                test=core.compile_pred(q["test"],{"$":self.dom},"$")
                end=next((i for i in parents if test(s["states"][i])),None)
                witness=None if end is None else dict(end=s["states"][end],steps=core.trace(parents,end))
            if witness is None:
                result["status"]="unreachable"
                o["issues"].append(k+" 静态成立，但要求的状态从初态不能到达")
            else:
                result.update(status="reachable",witness=witness)
        for k,v in o["goals"].items():
            if v.get("proof")=="requires_raw_induction":
                v["proof"]=("failed_raw_induction" if o["filtered"] or "filtered" in o["initial"]
                            else "preserved_without_post_filter")
        o["complete"]=True


def render(r):
    a=r.get("audit",{})
    if not a:return ""
    def data(v):return "`"+core.canonical(v)+"`"
    def names(values):return "、".join(values) or "无"
    lines=["## 公理审查",""]
    if a.get("consistent") is False:
        bad=a["contradiction"]
        lines+=["**没有可同时满足全部公理的状态。** 一个删减到不可再少的冲突组为 "+names(bad["core"])+"。",""]
        if bad["repair"]:
            lines+=["仅作诊断，放宽 "+names(bad["repair"]["relax"])+" 后可出现 "+data(bad["repair"]["example"])+"。",""]
    elif a.get("consistent"):
        lines+=["声明域中至少有一个满足所有公理的状态。业务是否遗漏仍须对照独立依据。",""]
    if not a.get("complete"):lines+=["审查未覆盖全部行为。下列内容仅限已查明的部分。",""]
    for name,options in a.get("orientation_choices",{}).items():
        lines.append("- "+name+" 有多条候选等式 "+names(options)+"。未指定定义方向，不承诺该字段唯一。")
    for d in a.get("definitions",[]):
        msg=("循环" if d["cyclic"] else "单向")+("定义" if d["declared"] else "等式候选")
        text="- "+msg+" "+names(d["fields"])+"。"
        if d["total_unique"]:text+="在所列输入上恰有一个解。"
        if "no_solution" in d:text+="无解输入 "+data(d["no_solution"])+"。"
        if "multiple" in d:
            p=d["multiple"]
            text+="同一输入 "+data(p["inputs"])+" 可得到 "+data(p["first"])+" 或 "+data(p["second"])+"。"
        if not d["input_exists"]:text+="没有符合上游定义的输入。"
        lines.append(text)
    for k,q in a.get("invariants",{}).items():
        if q["kind"]=="implied":lines.append(f"- {k} 可由 "+names(q["by"])+" 推出。")
        if q["kind"]=="tautology":lines.append(f"- {k} 在字段值域内恒真。")
    init=a.get("initial",{})
    if init.get("conflict",{}).get("core") and a.get("consistent"):
        lines.append("- 与初始条件相冲突的一组公理为 "+names(init["conflict"]["core"])+"。")
    if "filtered" in init:lines.append("- 被过滤的初态 "+data(init["filtered"])+"。违反 "+names(init["violates"])+"。")
    for q in a.get("filtered",[]):
        prefix=" → ".join(e["op"] for e in q["prefix"] or [])
        why=("从初态经 "+prefix if prefix else "从初态") if q["reachable"] else "从仅静态合法的前态"
        text=f"- {why}，在 {data(q['source'])} 执行 {q['op']}（{q['rule']}），输入 {data(q['context'])}。"
        text+="原规则允许 "+data(q["after"])+"，被 "+names(q["violates"])+" 排除。"
        if q["kept"]:text+="过滤后还保留 "+data(q["kept"][0])+"。"
        if q["bad_goals"]:text+="会触犯 "+names(q["bad_goals"])+"。"
        lines.append(text)
    for q in a.get("prerequisites",[]):
        why="缺少初始起点，环中的里程碑无法首次成立。" if q["blocked"] else "存在初始起点，不能单凭环判为死锁。"
        lines.append("- 前置依赖环 "+names(q["members"])+"。"+why)
    for k,q in a.get("cases",{}).items():
        msg={"possible":"存在静态见证","reachable":"存在可达路径","empty_in_domain":"与原始域或初始条件不相容",
             "excluded":"被公理排除","unreachable":"静态可行但从初态不可达"}[q["status"]]
        if q["kind"]=="reachable" and q["status"]=="possible":msg+="，尚未检查路径"
        lines.append(f"- {k}　{q['text']}　{msg}。")
        if q.get("repair"):
            rep=q["repair"]
            lines.append("  - 冲突组 "+names(q["core"])+"。仅在静态层放宽 "+names(rep["relax"])+" 后可出现 "+
                         data(rep["example"])+"。是否修改须依据业务来源决定。")
    if a.get("steps") and a.get("filtered"):
        lines.append("以下独立动作预期仅统计合法后继，前述被过滤结果仍阻止冻结。")
    for k,x in a.get("steps",{}).items():
        lines.append(f"- {k}　{x['text']}　匹配可达请求 {x['reachable']} 个，违例 {x['failures']} 个。")
        if "example" in x:
            e=x["example"]
            actual="许可结果 "+data(e["after"]) if e["after"] is not None else "判定 "+e["decision"]
            lines.append("  - 在 "+data(e["before"])+" 收到 "+x["op"]+"，输入 "+data(e["context"])+"，"+actual+"。")
        elif not x["reachable"]:lines.append("  - 没有可达输入，不能据此通过。")
    for k,g in a.get("goals",{}).items():
        if g.get("proof"):
            msg={"failed_raw_induction":"原始初态或动作未保持公理，不能据此宣告安全",
                 "preserved_without_post_filter":"已独立检查初态与原始后继均保持公理",
                 "requires_raw_induction":"还缺少原始初态和后继的归纳检查"}[g["proof"]]
            lines.append(f"- {k} 禁止情形被 "+names(g["core"])+" 排除。"+msg+"。")
    if not r.get("axioms"):lines+=["","没有附加的独立业务场景。覆盖范围限于原模型的明文义务。"]
    return "\n".join(lines)+"\n"
