"""Finite relational specification checker. Reads one JSON specification, never the application."""
import argparse
import importlib.util
from functools import lru_cache
import hashlib
import itertools
import json
import math
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path


def require(test, msg):
    if not test:
        raise ValueError(msg)


def unique(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, f"重复的键 {k}")
        out[k] = v
    return out


def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def keys(x, must, optional=""):
    required = set(must.split())
    require(isinstance(x, dict), "应为对象")
    require(required <= set(x), f"缺少 {sorted(required-set(x))}")
    extra = set(x) - required - set(optional.split())
    require(not extra, f"未识别字段 {sorted(extra)}")


def label(x):
    return isinstance(x, str) and bool(x.strip())


def domain(d):
    require(isinstance(d, dict), "变量域必须是对象")
    for k, v in d.items():
        require(k.isidentifier() and isinstance(v, list) and v, f"变量或值域无效 {k}")
        require(all(type(x) is type(v[0]) and type(x) in (str, int, bool) for x in v),
                f"{k} 需要同类型的字符串、整数或布尔值")
        require(len(set(v)) == len(v), f"{k} 的取值重复")
        require(not any(isinstance(x,str) and x.startswith(("$","@","^")) for x in v),
                f"{k} 的字符串不能以变量前缀开头")


def universe(d):
    names = sorted(d)
    return [dict(zip(names, vs)) for vs in itertools.product(*(d[k] for k in names))]


def compile_pred(expr, domains, permitted):
    """Build typed expressions without eval, imports, or callbacks from the model."""
    def node(e):
        if type(e) in (int, bool, str):
            if isinstance(e, str) and e.startswith(("$", "@", "^")):
                tag, name = e[0], e[1:]
                require(tag in permitted and name in domains[tag], f"此处不能用 {e}")
                n = "$@^".index(tag)
                return (type(domains[tag][name][0]), lambda env: env[n][name])
            return type(e), lambda env: e
        require(isinstance(e, list) and e and isinstance(e[0], str), f"表达式错误 {e}")
        op = e[0]
        nodes = [node(v) for v in e[1:]]
        kinds = [t for t, _ in nodes]
        fns = [f for _, f in nodes]
        size = len(nodes)
        require(size >= 1, f"{op} 缺少参数")
        if op in ("and", "or", "not", "implies", "iff", "count"):
            require(all(t is bool for t in kinds), f"{op} 需要布尔参数")
            if op in ("implies", "iff"):
                require(size == 2, f"{op} 需要两个参数")
            if op == "not":
                require(size == 1, "not 需要一个参数")
        elif op in ("eq", "ne", "one_of", "distinct"):
            require(len(set(kinds)) == 1 and size >= 2, f"{op} 需要同类型参数")
            require(size == 2 or op in ("one_of", "distinct"), f"{op} 需要两个参数")
        elif op in ("add", "sub", "lt", "le", "gt", "ge"):
            require(all(t is int for t in kinds) and (size == 2 or op == "add"), f"{op} 整数参数有误")
        else:
            raise ValueError(f"不支持的运算 {op}")
        # Specialize once after type checking. No code or expressions from the input are executed.
        first=fns[0]
        if op=="not": return bool,lambda env: not first(env)
        if size==2:
            second=fns[1]
            if op in ("eq","iff"): return bool,lambda env:first(env)==second(env)
            if op=="ne": return bool,lambda env:first(env)!=second(env)
            if op=="implies": return bool,lambda env:not first(env) or second(env)
            if op=="and": return bool,lambda env:first(env) and second(env)
            if op=="or": return bool,lambda env:first(env) or second(env)
            if op=="add": return int,lambda env:first(env)+second(env)
            if op=="sub": return int,lambda env:first(env)-second(env)
            if op=="lt": return bool,lambda env:first(env)<second(env)
            if op=="le": return bool,lambda env:first(env)<=second(env)
            if op=="gt": return bool,lambda env:first(env)>second(env)
            if op=="ge": return bool,lambda env:first(env)>=second(env)
        if op=="one_of" and all(type(v) in (str,bool,int) and
                not (isinstance(v,str) and v.startswith(("$","^","@"))) for v in e[2:]):
            accepted=frozenset(e[2:])
            return bool,lambda env:first(env) in accepted
        def evaluate(env):
            if op=="and":
                for fn in fns:
                    if not fn(env): return False
                return True
            if op=="or":
                for fn in fns:
                    if fn(env): return True
                return False
            vs=[fn(env) for fn in fns]
            if op=="one_of": return vs[0] in vs[1:]
            if op=="distinct": return len(set(vs))==len(vs)
            return sum(vs)
        return int if op in ("add", "sub", "count") else bool, evaluate
    kind, check = node(expr)
    require(kind is bool, f"谓词不是布尔表达式 {expr}")
    return lambda s, c=None, t=None: check((s, c, t))


EXTENSIONS = {"projection", "window", "deadline"}


@lru_cache(maxsize=4)
def extension(name):
    require(name in EXTENSIONS | {"prior"}, "未支持的检查类型")
    path = Path(__file__).resolve().with_name(name + ".py")
    spec = importlib.util.spec_from_file_location("fsm_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prepare(m):
    keys(m, "name version scope sources relations state context initial invariants operations goals questions",
         "small finite_reason")
    require(label(m["name"]) and label(m["version"]), "模型及版本必须命名")
    keys(m["scope"],"inside outside")
    require(all(label(s) for s in m["scope"].values()),"需说明范围内外")
    require(isinstance(m["questions"],list) and all(label(q) for q in m["questions"]), "疑问需逐条列出")
    for field in ("sources","relations","state","operations","goals"):
        require(isinstance(m[field],dict) and m[field],f"{field} 不能为空")
    domain(m["state"])
    domain(m["context"])
    require(isinstance(m["invariants"],dict), "invariants 需要对象")
    dom = {"$": m["state"], "^": m["state"], "@": m["context"]}
    ids, used = set(), set()
    def register(k):
        require(label(k) and k not in ids and k.isidentifier(), f"编号重复或不合法 {k}")
        ids.add(k)
    def basis(v, allowed):
        refs = v["from"]
        require(isinstance(refs,list) and refs and all(label(k) and k in allowed for k in refs),
                f"缺少有效业务来源 {refs}")
        used.update(refs)
    for k,v in m["sources"].items():
        register(k)
        keys(v,"kind text","requires assumed")
        expected=v.get("requires",[])
        require(isinstance(expected,list) and set(expected)<=STRENGTHS and type(v.get("assumed",False)) is bool,
                f"{k} 来源量词或假设标记不合法")
        require(v["kind"] in ("user","product","domain","contract") and label(v["text"]),
                f"{k} 须为带原文的独立业务来源")
    sources = set(m["sources"])
    for k,r in m["relations"].items():
        register(k)
        keys(r,"from meaning vars")
        basis(r,sources)
        require(label(r["meaning"]) and isinstance(r["vars"],list) and r["vars"]
                and set(r["vars"])<=set(m["state"]), f"{k} 未说明关系或状态变量")
    refs = sources | set(m["relations"])
    keys(m["initial"],"from test")
    basis(m["initial"],refs)
    initial = compile_pred(m["initial"]["test"],dom,"$")
    inv, actions, goals = {}, {}, {}
    for k,r in m["invariants"].items():
        register(k)
        keys(r,"from test")
        basis(r,refs)
        inv[k] = compile_pred(r["test"],dom,"$")
    for op, cases in m["operations"].items():
        register(op)
        require(isinstance(cases,list) and cases, f"{op} 缺少操作分支")
        actions[op] = []
        for r in cases:
            cid, decision = r["id"], r["decision"]
            register(cid)
            require(decision in ("allow","deny","open"), f"未识别的判定 {decision}")
            base = "id from when decision"
            if decision == "allow":
                keys(r,base+" writes post","many effect")
                w = r["writes"]
                require(isinstance(w,list) and set(w)<=set(m["state"]) and len(w)==len(set(w)),
                        f"{cid} 写集无效")
                require(type(r.get("many",False)) is bool and r.get("effect","change") in
                        ("change","same","either"),f"{cid} 结果约束无效")
                post = compile_pred(r["post"],dom,"$@^")
            else:
                keys(r,base)
                post = None
            basis(r,refs)
            actions[op].append((r,compile_pred(r["when"],dom,"$@"),post))
    for k,g in m["goals"].items():
        register(k)
        kind = g["kind"]
        basis(g,refs)
        if kind in EXTENSIONS:
            goals[k]=(g,extension(kind).prepare(sys.modules[__name__],g,actions,dom),None)
            continue
        require(kind in ("reach","avoid","recover","entry","progress","serial","forbid"),
                f"{k} 目标类型错误")
        if kind=="serial":
            keys(g,"kind from where plans observe")
            goals[k]=(g,plan_steps(g,actions,dom),compile_pred(g["where"],dom,"$"))
            continue
        extra={"recover":" where","entry":" where via","forbid":" via when",
               "progress":" where require control"}.get(kind,"")
        keys(g,"kind from target"+extra)
        if kind in ("entry","forbid"):
            require(isinstance(g["via"],list) and g["via"] and set(g["via"])<=set(actions),f"{k} 操作未定义")
        if kind=="progress":
            ctrl=g["control"]
            require(g["require"] in ("possible","strategy","inevitable"), f"{k} 进度量词错误")
            require(isinstance(ctrl,list) and len(ctrl)==len(set(ctrl)) and set(ctrl)<=set(m["context"]),
                    f"{k} 要明确可控的上下文字段")
        pred=compile_pred(g["when"],dom,"$@") if kind=="forbid" else compile_pred(g.get("where",True),dom,"$@" if kind=="entry" else "$")
        goals[k]=(g,compile_pred(g["target"],dom,"$"),pred)
    require(not refs-used, f"未参与推导的来源或关系 {sorted(refs-used)}")
    scopes = []
    require(("small" in m) != ("finite_reason" in m), "提供 small 对照域或 finite_reason 封闭域依据，二选一")
    if "small" in m:
        keys(m["small"],"", "state context")
        combo=[]
        for field in ("state","context"):
            full=m[field]
            sub = m["small"].get(field,{})
            domain(sub)
            for k,values in sub.items():
                require(k in full and type(values[0]) is type(full[k][0]) and set(values)<=set(full[k]),
                        f"{k} 的小域并非子集")
            combo.append({**full,**sub})
        require(any(len(v)<len(m[key][k]) for key,d in zip(("state","context"),combo)
                    for k,v in d.items()), "小域没有缩小")
        scopes.append(("small",*combo))
    else:
        require(label(m["finite_reason"]), "缺封闭有限域依据")
    scopes.append(("full",m["state"],m["context"]))
    return initial, inv, actions, goals, scopes


def explore(starts,adj):
    parent = {s:None for s in sorted(starts)}
    queue = deque(parent)
    while queue:
        s=queue.popleft()
        for t,edge in adj[s]:
            if t not in parent:
                parent[t]=(s,edge)
                queue.append(t)
    return parent


def trace(parents, t, reverse=False):
    seq=[]
    while parents[t] is not None:
        t,edge=parents[t]
        seq.append(edge)
    return seq if reverse else seq[::-1]



STRENGTHS={"reach","avoid","entry","possible","strategy","inevitable","serial","forbid"} | EXTENSIONS


def strength(goal):
    return {"recover":"possible","progress":goal.get("require")}.get(goal["kind"],goal["kind"])


def grounding(m):
    """Obligations are recorded at elicitation, independently of the later goal encoding."""
    attest=set()
    problems=[]
    for k,s in m["sources"].items():
        if s.get("assumed"):
            problems.append(f"{k} 是待确认假设，仅作条件推演")
        attest.update((k,a) for a in s.get("requires",[]))
    discharged=set()
    for k,g in m["goals"].items():
        pairs={(ref,strength(g)) for ref in g["from"]} & attest
        if not pairs:
            problems.append(f"{k} 缺少明确标注 {strength(g)} 的上游来源，复核原话的量词")
        discharged.update(pairs)
    for k,a in sorted(attest-discharged):
        problems.append(f"{k} 声明的 {a} 没有相应检查，不能用更弱结论代替")
    return problems


def plan_steps(g,actions,dom):
    require(isinstance(g["plans"],dict) and len(g["plans"])>=2,"需要至少两条相互独立的事件序列")
    obs=g["observe"]
    require(isinstance(obs,list) and obs and set(obs)<=set(dom["$"]) and len(set(obs))==len(obs),
            "必须指定最终可观察字段")
    parsed={}
    for actor,steps in g["plans"].items():
        require(actor.isidentifier() and isinstance(steps,list) and steps,"序列缺少名称或步骤")
        parsed[actor]=[]
        for item in steps:
            if isinstance(item,str):
                item={"op":item,"context":{}}
            keys(item,"op context")
            ctx=item["context"]
            require(item["op"] in actions and isinstance(ctx,dict) and set(ctx)==set(dom["@"]),
                    f"{actor} 的操作或上下文不完整")
            require(all(type(v) is type(dom["@"][k][0]) and v in dom["@"][k] for k,v in ctx.items()),
                    f"{actor} 的上下文不在完整域中")
            parsed[actor].append((item["op"],ctx))
    return parsed


def interleavings(g,plans,states,ctxs,matrix,roots,forward,cap):
    """All fixed-length interleavings versus all serial histories, per initial state."""
    lookup={(r["src"],r["op"],canonical(ctxs[r["context"]])):r for r in matrix}
    actors=sorted(plans)
    total=sum(map(len,plans.values()))
    require(total<=cap, "交错序列超过预算")
    count=0
    stats=Counter()
    witness=None
    for root in roots:
        serial={}
        mixed={}
        # A path is stored only for the first realization of each observable result.
        todo=[(root,(0,)*len(actors),(),{},True)]
        while todo:
            count+=1
            require(count<=cap,"交错推演超出预算，请缩小并发窗口")
            i,offsets,path,answers,ordered=todo.pop()
            if len(path)==total:
                key=canonical(dict(final={k:states[i][k] for k in g["observe"]},reply=answers))
                (serial if ordered else mixed).setdefault(key,list(path))
                stats["serial_runs" if ordered else "mixed_runs"]+=1
                continue
            for p,actor in enumerate(actors):
                index=offsets[p]
                if index==len(plans[actor]):
                    continue
                op,ctx=plans[actor][index]
                row=lookup.get((i,op,canonical(ctx)))
                if row is None or row["decision"] not in ("allow","deny") or (
                    row["decision"]=="allow" and not row["targets"]):
                    stats["unresolved_prefixes"]+=1
                    continue
                new_offsets=offsets[:p]+(index+1,)+offsets[p+1:]
                still_serial=ordered and (not index or path[-1]["actor"]==actor)
                for dst in row["targets"] if row["decision"]=="allow" else [i]:
                    e=dict(actor=actor,src=i,dst=dst,op=op,context=row["context"],
                           rule=row["rules"][0],decision=row["decision"])
                    require(len(todo)+count<cap,"交错枚举达到预算，未作通过判定")
                    todo.append((dst,new_offsets,path+(e,),{**answers,actor:row["decision"]},still_serial))
        diff=set(mixed)-set(serial)
        stats["serial_outcomes"]+=len(serial)
        stats["mixed_outcomes"]+=len(mixed)
        stats["nonserial_outcomes"]+=len(diff)
        if not serial:
            stats["missing_serial_reference"]+=1
        if diff and witness is None:
            key=sorted(diff)[0]
            witness=dict(before=states[root],prefix=trace(forward,root),path=mixed[key],
                         observed=json.loads(key),serial_alternatives=[json.loads(v) for v in sorted(serial)[:6]],
                         serial_example=next(iter(serial.values()),[]))
    return dict(kind="serial",starts=roots,counts=dict(stats),witness=witness,
                observe=g["observe"],complete=not stats["unresolved_prefixes"])


def obstruction(roots,forward,adj,avoid,cap):
    """Minimize prefix to the obligation plus a finite dead end or a stem and repeating cycle."""
    work=0
    best=None
    def take(prefix,stem,loop,stuck):
        nonlocal best
        cost=len(prefix)+len(stem)+len(loop)
        if best is None or cost<best[0]:
            best=(cost,dict(prefix=prefix,stem=stem,cycle=loop,dead_end=stuck))
    for root in roots:
        prefix=trace(forward,root)
        pre={root:None}
        todo=deque([root])
        while todo:
            u=todo.popleft()
            stem=trace(pre,u)
            if best and len(stem)+len(prefix)>=best[0]:
                continue
            if not adj[u]:
                take(prefix,stem,[],u)
                continue
            # Shortest cycle containing u which avoids the target.
            loop={u:None}
            search=deque([u])
            found=False
            while search and not found:
                node=search.popleft()
                for nxt,e in adj[node]:
                    work+=1
                    require(work<=cap,"寻找最短循环超出预算，请缩减状态域")
                    if nxt not in avoid:
                        continue
                    if nxt==u:
                        take(prefix,stem,trace(loop,node)+[e],None)
                        found=True
                        break
                    if nxt not in loop:
                        loop[nxt]=(node,e)
                        search.append(nxt)
            for nxt,e in adj[u]:
                if nxt in avoid and nxt not in pre:
                    pre[nxt]=(u,e)
                    todo.append(nxt)
    return best[1] if best else None


def progress(g,starts,wanted,forward,back,adj,matrix,contexts,cap):
    """Least fixed points. An unavailable input cannot witness guaranteed progress."""
    actions=defaultdict(lambda:defaultdict(list))
    for r in matrix:
        ctx=contexts[r["context"]]
        chosen=tuple((k,ctx[k]) for k in g["control"])
        actions[r["src"]][(r["op"],chosen)].append(r)
    win={i:0 for i in wanted}
    must=dict(win)
    policy={}
    work=0
    while True:
        new_win={}
        new_must={}
        for i,groups in actions.items():
            if i not in win:
                for (op,control),rows in groups.items():
                    work+=len(rows)
                    if all(r["targets"] and all(t in win for t in r["targets"]) for r in rows):
                        new_win[i]=1+max(win[t] for r in rows for t in r["targets"])
                        policy[str(i)]=dict(op=op,choose=dict(control),max_steps=new_win[i])
                        break
            if i not in must and adj[i]:
                work+=len(adj[i])
                if all(t in must for t,e in adj[i]):
                    new_must[i]=1+max(must[t] for t,_ in adj[i])
        require(work<=cap,"进度证明超过预算，缩小切片")
        if not new_win and not new_must:
            break
        win.update(new_win)
        must.update(new_must)
    kinds={"possible":set(back),"strategy":set(win),"inevitable":set(must)}
    failed={key:[i for i in starts if i not in domain] for key,domain in kinds.items()}
    detail=dict(required=g["require"],obligated=starts,failures=failed,
                guarantee_policy=policy,all_paths_bound={str(i):n for i,n in must.items()},
                free_context=[k for k in contexts[0] if k not in g["control"]])
    if failed["possible"]:
        detail["unreachable_from"]=dict(state=failed["possible"][0],prefix=trace(forward,failed["possible"][0]))
    if failed["strategy"]:
        i=failed["strategy"][0]
        # Show how the environment can defeat each possible first command, even when
        # one individual command has a successful outcome.
        reasons=[]
        for (op,chosen),rows in actions[i].items():
            for r in rows:
                outside=[t for t in r["targets"] if t not in win]
                if outside or not r["targets"]:
                    reasons.append(dict(op=op,choose=dict(chosen),environment=contexts[r["context"]],
                                        decision=r["decision"],counter_target=outside[0] if outside else None))
                    break
        detail["no_strategy"]=dict(state=i,prefix=trace(forward,i),responses=reasons)
    if failed["inevitable"]:
        detail["obstruction"]=obstruction(failed["inevitable"],forward,adj,set(forward)-set(must),cap)
    return detail


def analyze(scope, compiled, cap):
    name,state_dom,ctx_dom=scope
    initial,inv,actions,goals,_=compiled
    full=name=="full"
    n=math.prod(len(a) for a in state_dom.values())
    c=math.prod(len(a) for a in ctx_dom.values())
    require(n <= cap and n*c*len(actions)<=cap, f"{name} 超出枚举预算，缩小关系切片并保留交界条件")
    issues=Counter()
    samples={}
    def problem(kind, detail):
        issues[kind]+=1
        samples.setdefault(kind,detail)
    legal, violations = [], {}
    raw=universe(state_dom)
    inv_kills=Counter()
    for s in raw:
        fails=[k for k,f in inv.items() if not f(s)]
        if not fails:
            legal.append(s)
        if len(fails)==1:
            inv_kills[fails[0]]+=1
            violations.setdefault(fails[0],s)
    require(len(legal)*c*sum(map(len,actions.values()))<=cap, f"{name} 分支总数超过预算，请按操作分片")
    contexts=universe(ctx_dom)
    if not legal: problem("无合法状态",state_dom)
    starts={i for i,s in enumerate(legal) if initial(s)}
    if not starts: problem("无合法初态",state_dom)
    if full:
        for k in inv:
            if not inv_kills[k]: problem("删除不变量后无独立反例",k)
    adj,rev = defaultdict(list),defaultdict(list)
    rules = {r["id"]:r for cases in actions.values() for r,_,_ in cases}
    ops = {r["id"]:op for op,cases in actions.items() for r,_,_ in cases}
    matrix,examples=[],{}
    cases, mutants = Counter(), Counter()
    # Separate semantic feasibility from product authorization. No new edge is admitted here.
    # Each write set induces an equivalence relation on immutable fields. Preserve state IDs and order.
    frames,by_rule={},{}
    for cid,rule in rules.items():
        if rule["decision"]!="allow":
            continue
        immutable=tuple(k for k in sorted(state_dom) if k not in rule["writes"])
        if immutable not in frames:
            buckets={}
            sliced=[]
            for z,t in enumerate(legal):
                bucket=buckets.setdefault(tuple(t[k] for k in immutable),[])
                bucket.append(z)
                sliced.append(bucket)
            frames[immutable]=sliced
        by_rule[cid]=frames[immutable]
    visits=full_visits=fallback=0
    forced=defaultdict(list)
    for i,s in enumerate(legal):
        for j,ctx in enumerate(contexts):
            for op, branches in actions.items():
                hits=[(r,post) for r,when,post in branches if when(s,ctx)]
                row=dict(src=i,context=j,op=op,rules=[r["id"] for r,_ in hits],targets=[])
                matrix.append(row)
                if not hits or (len(hits)==1 and hits[0][0]["decision"]!="allow"):
                    # Disregard the allow guard only. These are hypothetical legal results,
                    # never successors in forward/backward reachability.
                    possible={}
                    for rule,_,outcome in branches:
                        if outcome is None:
                            continue
                        group=by_rule[rule["id"]][i]
                        visits+=len(group)
                        full_visits+=len(legal)
                        require(visits+fallback<=cap,"后继候选超过预算，无法判定")
                        candidates=[z for z in group if outcome(s,ctx,legal[z])]
                        if candidates:
                            possible[rule["id"]]=candidates
                    if possible:
                        row["if_guard_relaxed"]=possible
                if not hits:
                    row["decision"]="open"
                    problem("未规定",row)
                    continue
                if len(hits)>1:
                    row["decision"]="overlap"
                    problem("分支重叠",row)
                    continue
                r,post=hits[0]
                cid=r["id"]
                cases[cid]+=1
                row["decision"]=r["decision"]
                if r["decision"]=="open":
                    problem("明确待定",row)
                    continue
                if r["decision"]=="allow":
                    effect=r.get("effect","change")
                    group=by_rule[cid][i]
                    visits+=len(group)
                    full_visits+=len(legal)
                    require(visits+fallback<=cap,"后继候选超过预算，无法判定")
                    for z in group:
                        t=legal[z]
                        if not post(s,ctx,t):
                            # Remove only the declared postcondition and find a legal but wrong result.
                            if r["writes"]:
                                mutants[cid]+=1
                                examples.setdefault(cid,dict(src=i,context=j,wrong_target=z,mutation="drop_post"))
                            continue
                        row["targets"].append(z)
                        if (effect=="change" and z==i) or (effect=="same" and z!=i):
                            problem("实际变化与所声明效果不符",row)
                    if not row["targets"]:
                        # Only a failed write needs the wider diagnostic search.
                        if len(group)<len(legal):
                            for z,t in enumerate(legal):
                                fallback+=1
                                require(visits+fallback<=cap,"联动字段诊断超过预算，无法判定")
                                if post(s,ctx,t):
                                    blocked=[k for k in s if k not in r["writes"] and t[k]!=s[k]]
                                    if blocked:
                                        row["frame_example"]=dict(candidate=z,blocked_fields=blocked)
                                        break
                        problem("允许但无合法后继",row)
                        continue
                    row.pop("frame_example",None)
                    projections={k:sorted({legal[z][k] for z in row["targets"]}) for k in sorted(r["writes"])}
                    row["forced_change"]={k:v[0] for k,v in projections.items() if len(v)==1 and v[0]!=s[k]}
                    row["free_choices"]={k:v for k,v in projections.items() if len(v)>1}
                    row["must_change"]=sorted(k for k,v in projections.items() if s[k] not in v)
                    forced[cid].append(set(row["must_change"]))
                    if len(row["targets"])>1 and not r.get("many",False):
                        problem("未声明的多解",row)
                    for z in row["targets"]:
                        edge=dict(src=i,op=op,context=j,dst=z,rule=cid)
                        adj[i].append((z,edge))
                        rev[z].append((i,edge))
    forward=explore(starts,adj)
    # Compare mutated decisions against the already constructed reference relation.
    live=Counter()
    rank={i:n for n,i in enumerate(forward)}
    pending={}
    def priority(row):
        return rank.get(row["src"],len(legal)+1)
    accepted={(i,e["context"],e["op"],z) for i,edges in adj.items() for z,e in edges}
    rejects={(r["src"],r["context"],r["op"]) for r in matrix if r["decision"]=="deny"}
    for row in matrix:
        i,j=row["src"],row["context"]
        if len(row["rules"])==1 and i in forward:
            live[row["rules"][0]]+=1
        if row["decision"] in ("open","overlap"):
            k=(row["op"],tuple(row["rules"]))
            if k not in pending or priority(row)<priority(pending[k]):
                pending[k]=row
            continue
        cid=row["rules"][0]
        if row["decision"]=="deny":
            possible=row.get("if_guard_relaxed",{})
            # A failed permission check may produce a perfectly legal but unauthorized target.
            z=next((t for zs in possible.values() for t in zs if t!=i),i)
            if (i,j,row["op"],z) not in accepted:
                mutants[cid]+=1
                examples.setdefault(cid,dict(src=i,context=j,mutation="bypass_deny",wrong_target=z))
        elif not rules[cid]["writes"] and (i,j,row["op"]) not in rejects:
            mutants[cid]+=1
            examples.setdefault(cid,dict(src=i,context=j,mutation="deny_read",wrong_decision="deny"))
    if full:
        for k,r in rules.items():
            if not cases[k]: problem("分支没有独立适用情形",k)
            elif r["decision"]=="allow" and not live[k]:
                problem("允许分支从初态不可达",k)
            if r["decision"]!="open" and not mutants[k]:
                problem("操作变异没有区分力",k)
    dead=[i for i in forward if not adj[i]]
    results={}
    for k,(g,target,where) in goals.items():
        if g["kind"] in EXTENSIONS:
            q=extension(g["kind"]).evaluate(sys.modules[__name__],g,target,legal,contexts,matrix,
                                             forward,starts,adj,cap)
            results[k]=q
            for reason in q["issues"]:
                problem(reason,k)
            continue
        if g["kind"]=="serial":
            roots=[i for i in forward if where(legal[i])]
            q=results[k]=interleavings(g,target,legal,contexts,matrix,roots,forward,cap)
            if not roots: problem("交错场景起点不可达",k)
            elif not q["complete"] or q["counts"].get("missing_serial_reference"):
                problem("交错或串行基准存在未规定的步骤",k)
            elif q["witness"]:
                problem("并发结果不等价于任一串行顺序",k)
            continue
        if g["kind"]=="forbid":
            matches=[r for r in matrix if r["src"] in forward and r["op"] in g["via"]
                     and where(legal[r["src"]],contexts[r["context"]])]
            bad=[dict(src=r["src"],context=r["context"],op=r["op"],dst=t,rule=r["rules"][0])
                 for r in matches for t in r["targets"] if target(legal[t])]
            q=results[k]=dict(kind="forbid",situations=len(matches),forbidden_edges=bad)
            if not matches: problem("受保护的前态或上下文不可达",k)
            if not any(target(s) for s in legal): problem("禁止边目标为空，需复核目标条件",k)
            if bad:
                e=min(bad,key=lambda x:rank[x["src"]])
                q["counterexample"]=trace(forward,e["src"])+[e]
                problem("存在明确禁止的操作",dict(goal=k,path=q["counterexample"]))
            continue
        wanted={i for i,s in enumerate(legal) if target(s)}
        back=explore(wanted,rev)
        actual=[i for i in forward if i in wanted]
        why=[i for i in forward if where(legal[i])] if g["kind"] in ("recover","progress") else []
        q=results[k]=dict(kind=g["kind"],targets=sorted(wanted),reachable_targets=actual,
                          can_reach=sorted(back),reachable_predecessors=sorted(set(back)&set(forward)))
        q["incoming"]=[e for t in sorted(wanted) for s,e in rev[t] if s in forward and s not in wanted]
        kind=g["kind"]
        if actual and kind not in ("recover","progress"):
            q["shortest"]=trace(forward,actual[0])
        step_rows=[r for r in matrix if r["targets"] and any(t in wanted for t in r["targets"])]
        q["may_pre"]=[[r["src"],r["context"],r["op"]] for r in step_rows]
        q["must_pre"]=[[r["src"],r["context"],r["op"]] for r in step_rows
                       if all(t in wanted for t in r["targets"])]
        if kind in ("reach","entry") and not actual:
            problem("目标没有从初态到达的路径",k)
        if kind=="avoid" and not wanted:
            q["excluded_by_domain_or_invariant"]=True
            if full and not any(target(s) for s in raw):
                problem("禁止目标在原始取值域为空，核对拼写或抽象范围",k)
        if kind=="avoid" and actual:
            problem("可达禁止状态",dict(goal=k,end=actual[0],path=q["shortest"]))
        if kind=="entry":
            q["outside_sources"]=sorted({e["src"] for e in q["incoming"]})
            if not q["incoming"] or (starts & wanted):
                problem("入口无证据或初态已在目标内",k)
            for e in q["incoming"]:
                if e["op"] not in g["via"] or not where(legal[e["src"]],contexts[e["context"]]):
                    problem("反推发现未授权入口",dict(goal=k,path=trace(forward,e["src"])+[e]))
        if kind=="progress":
            q["progress"]=progress(g,why,wanted,forward,back,adj,matrix,contexts,cap)
            if not any(i not in wanted for i in why):
                problem("没有非平凡的可达进度起点",k)
            elif q["progress"]["failures"][g["require"]]:
                problem({"possible":"存在无完成路径的起点","strategy":"不存在保证完成的策略",
                         "inevitable":"存在无法收尾的允许执行"}[g["require"]],k)
        if kind=="recover":
            if not why: problem("恢复义务的起点不可达",k)
            q["no_return"]=[s for s in why if s not in back]
            if q["no_return"]:
                i=q["no_return"][0]
                problem("从可达状态不能抵达恢复目标",dict(goal=k,stuck=i,path=trace(forward,i)))
            else:
                paths=[s for s in why if s not in wanted]
                if paths:
                    q["one_recovery"]=trace(back,min(paths,key=lambda i:len(trace(back,i))),reverse=True)
                elif why: problem("恢复义务仅在目标自身成立",k)
    counts=Counter(r["decision"] for r in matrix)
    return dict(scope=name,raw=n,legal=len(legal),initial=sorted(starts),states=legal,contexts=contexts,
                reachable=sorted(forward),unreachable=sorted(set(range(len(legal)))-set(forward)),
                no_allowed_successor=sorted(dead),decisions=dict(counts),transitions=sum(len(e) for e in adj.values()),
                search=dict(immutable_indexes=len(frames),candidates=visits,full_scan=full_visits,
                            diagnostic_visits=fallback),
                problems=dict(issues),witnesses=samples,
                pending_examples=[dict(**row,steps=trace(forward,row["src"]) if row["src"] in forward else None)
                                  for row in sorted(pending.values(),key=priority)],
                invariant_mutations={k:dict(distinguished=inv_kills[k],example=violations.get(k)) for k in inv},
                branch_checks={k:dict(operation=ops[k],source_contexts=cases[k],reachable_contexts=live[k],
                    mandatory_changes=sorted(set.intersection(*forced[k])) if forced[k] else [],
                    distinguished=mutants[k],example=examples.get(k)) for k in rules},goals=results,matrix=matrix)


def stability(small,large):
    def index(x):
        states=[canonical(s) for s in x["states"]]
        ctx=[canonical(c) for c in x["contexts"]]
        return {(states[r["src"]],ctx[r["context"]],r["op"]):
                (r["decision"],sorted(states[t] for t in r["targets"])) for r in x["matrix"]}
    prev,now=index(small),index(large)
    changes=[k for k,v in prev.items() if now.get(k)!=v]
    return dict(shared=len(prev),changed=len(changes),example=changes[:1])


def render(m,report):
    s=report["scopes"][-1]
    out=["# "+m["name"]+" · "+m["version"],"",report["result"],"",
         "范围内　"+m["scope"]["inside"],"","范围外　"+m["scope"]["outside"],"",
         "## 需要决定的事",""]
    if report.get("prior"):
        out.extend(["已绑定先验记录　"+report["prior"]["seal"][:12]+"。人工复核业务出处与接触顺序。",""])
    for q in report["blockers"]:
        out.append("- "+q)
    if not report["blockers"]:
        out.append("在已列范围内，声明的业务要求均满足。额外推演的更强条件可能不成立。")
    out+=["","## 规模和可达性","","| 域 | 候选状态 | 合法 | 可达 | 允许的边 | 拒绝情形 | 待定 | 重叠 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for a in report["scopes"]:
        d=a["decisions"]
        out.append(f"| {a['scope']} | {a['raw']} | {a['legal']} | {len(a['reachable'])} | {a['transitions']} | "
                   f"{d.get('deny',0)} | {d.get('open',0)} | {d.get('overlap',0)} |")
    out+=["","状态和上下文以各域自己的序号表示。拒绝不会被算成一次成功的自环。","","## 正向与反向",""]
    def step(e):
        return f"#{e['src']} → {e['op']}({canonical(s['contexts'][e['context']])}) → #{e['dst']}"
    if report["blockers"]:
        out+=["下述见证只针对已列的候选转移。若有未知、重叠或矛盾，结论暂不能用来承诺产品行为。",""]
    for k,q in s["goals"].items():
        if q["kind"] in EXTENSIONS:
            out.extend(extension(q["kind"]).render(k,q,s,step))
            continue
        if q["kind"]=="serial":
            a=q["counts"]
            out.append(f"- {k}　固定序列交错。串行执行 {a.get('serial_runs',0)} 条，交错执行 "
                       f"{a.get('mixed_runs',0)} 条，未决前缀 {a.get('unresolved_prefixes',0)} 条。")
            if not q["complete"]:
                out.append("  - 有前缀缺失，不能确定全部串行对照。")
            elif q["witness"]:
                w=q["witness"]
                out.extend(["  - 交错次序　"+" → ".join(e["actor"]+"."+e["op"] for e in w["path"]),
                            "  - 交错产生了串行顺序没有的结果　`"+canonical(w["observed"])+"`",
                            "  - 串行结果举例　`"+canonical(w["serial_alternatives"][:2])+"`"])
            elif q["starts"]:
                out.append("  - 已列交错的最终观察均能在同起点的串行执行中出现。")
            continue
        if q["kind"]=="forbid":
            out.append(f"- {k}　禁止的操作。检查 {q['situations']} 种可达前态与上下文，发现 {len(q['forbidden_edges'])} 条违规边。")
            if q.get("counterexample"):
                out.append("  - 最短反例　"+"，".join(map(step,q["counterexample"])))
            continue
        if q["kind"]=="progress":
            p=q["progress"]
            out.append(f"- {k}　进度义务覆盖 {len(p['obligated'])} 个可达起点。")
            for name,title in (("possible","有一条完成路径"),("strategy","操作者能保证完成"),("inevitable","每条允许执行都会完成")):
                note="（业务要求）" if p["required"]==name else ""
                failures=p["failures"][name]
                value=("有 "+str(len(failures))+" 个起点不成立") if failures else ("成立" if p["obligated"] else "无起点")
                out.append("  - "+title+note+"　"+value)
            for i in p["obligated"]:
                act=p["guarantee_policy"].get(str(i))
                if act:
                    out.append(f"  - 可用策略举例　#{i} 选择 {act['op']} {canonical(act['choose'])}，最迟 {act['max_steps']} 步完成。")
                    break
            if p["obligated"] and not p["failures"]["inevitable"]:
                bound=max(p["all_paths_bound"][str(i)] for i in p["obligated"])
                out.append(f"  - 从任一义务起点算起，所有允许执行最迟 {bound} 步到达。")
            if p.get("obstruction"):
                w=p["obstruction"]
                tag="违例" if p["required"]=="inevitable" else "任意调度下的风险"
                out.append(f"  - {tag}　"+"，".join(map(step,w["prefix"]+w["stem"]+w["cycle"])))
                if w["cycle"]: out.append("  - 可重复的循环　"+"，".join(map(step,w["cycle"])))
                else: out.append(f"  - #{w['dead_end']} 停滞且没有达到目标。")
            continue
        out.append(f"- {k}　{q['kind']}。可达目标 {len(q['reachable_targets'])} 个，"
                   f"有路径到目标的合法状态 {len(q['can_reach'])} 个。")
        for name,txt in [("shortest","最短路径"),("one_recovery","一条恢复路径")]:
            if name in q:
                out.append("  - "+txt+"　"+("，".join(map(step,q[name])) or "初态已满足"))
        if q["kind"]=="entry":
            out.append("  - 可达的外部入口　"+("，".join(map(step,q["incoming"][:4])) or "无"))
        if q.get("excluded_by_domain_or_invariant"):
            out.append("  - 目标在有限合法域中为空。这里只验证了定义的排除效果。")
    out+=["","## 如何读状态编号",""]
    shown=set(range(min(8,len(s["states"]))))
    for q in s["goals"].values():
        for group in ("shortest","one_recovery","counterexample"):
            for e in q.get(group,[]):
                if isinstance(e,dict) and "src" in e: shown.update([e["src"],e["dst"]])
    for i in sorted(shown):
        state=s["states"][i]
        out.append(f"- #{i}　`{canonical(state)}`")
    if len(s["states"])>len(shown): out.append("其余编号见完整结果中的 states。")
    out+=["","## 仅从过滤后的合法后继推导字段变化",""]
    if report.get("audit",{}).get("filtered"):
        out.append("原始动作还可能产生上文列出的被过滤结果。下表不能用作原始写入的保证。")
    for k,c in s["branch_checks"].items():
        if c["mandatory_changes"]:
            out.append(f"- {c['operation']} / {k}　"+ "、".join(c["mandatory_changes"]))
    out+=["","## 反例和未决情形",""]
    for x in s["pending_examples"]:
        path=x["steps"]
        how="已知关系下暂不可达" if path is None else ("，".join(map(step,path)) or "从初态开始")
        who=canonical(s["contexts"][x["context"]])
        src=canonical(s["states"][x["src"]])
        rule="、".join(x["rules"]) or "未覆盖"
        out.append(f"- {rule} · {x['decision']}　{how}。在 `{src}` 请求 {x['op']}，上下文 `{who}`。")
    for a in report["scopes"]:
        for k,w in a["witnesses"].items():
            if a["scope"]=="full" and k in ("未规定","明确待定","分支重叠"):
                continue
            if isinstance(w,dict) and "src" in w:
                w=dict(w,state=a["states"][w["src"]],inputs=a["contexts"][w["context"]])
            out.append(f"- {a['scope']} · {k}　`{canonical(w)}`")
    if not any(a["witnesses"] for a in report["scopes"]):
        out.append("过滤后的许可表没有额外的分支反例。对原始动作的检查以公理审查为准。")
    out+=["","## 依据与定位",""]
    for k,g in m["goals"].items():
        out.append(f"- {k}　{strength(g)}。依据 {', '.join(g['from'])}。")
    for k,r in m["sources"].items():
        if r.get("requires") or r.get("assumed"):
            tag="（待确认）" if r.get("assumed") else ""
            out.append(f"- {k}{tag}　{r['text']}")
    for k,r in m["relations"].items():
        out.append(f"- {k}　{r['meaning']}（{', '.join(r['from'])}）")
    for k,r in m["invariants"].items():
        out.append(f"- {k}　依据 {', '.join(r['from'])}。移除后可区分 {s['invariant_mutations'][k]['distinguished']} 个状态。")
    for op,rs in m["operations"].items():
        for r in rs:
            c=s["branch_checks"][r["id"]]
            out.append(f"- {op} / {r['id']}　{r['decision']}。依据 {', '.join(r['from'])}。"
                       f"可达情形 {c['reachable_contexts']}，变异可区分 {c['distinguished']}。")
    out+=["","完整的业务来源、状态字典、操作矩阵、反例和逆向结果保存在同目录 JSON 中。",
          "只对声明的有限域、可控项和交错窗口负责。恢复路径只证明存在性。求解器只读取了模型与自身。"]
    return "\n".join(out)+"\n"


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model",type=Path)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--freeze",action="store_true")
    ap.add_argument("--axioms",type=Path,help="转入完整公理审查")
    ap.add_argument("--prior",type=Path,help="先验业务记录的快照")
    ap.add_argument("--budget",type=int,default=2_000_000)
    args=ap.parse_args()
    m=json.loads(args.model.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    if args.axioms or (args.freeze and isinstance(m,dict) and m.get("invariants")):
        import subprocess
        return subprocess.call([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).with_name("prove.py")),*sys.argv[1:]])
    checks=prepare(m)
    scopes=[analyze(s,checks,args.budget) for s in checks[-1]]
    reasons=list(m["questions"])+grounding(m)
    modules={g["kind"] for g in m["goals"].values()} & EXTENSIONS
    prior=None
    if args.prior:
        prior=json.loads(args.prior.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
        reasons.extend(extension("prior").verify(prior,m))
        modules.add("prior")
    elif modules:
        reasons.append("扩展目标需要独立的业务记录，使用 --prior 绑定原句和预期")
    for s in scopes:
        reasons.extend(f"{s['scope']} · {kind} × {num}" for kind,num in s["problems"].items())
    stability_report=None
    if len(scopes)==2:
        stability_report=stability(*scopes)
        if stability_report["changed"]:
            reasons.append("扩大范围后原有源和上下文的判定或后继改变，需解释后重新分片")
    lock=args.freeze and not reasons
    result="有待决项，未冻结" if reasons else ("已冻结有限规范" if lock else "可供复核，尚未冻结")
    report=dict(format=2,result=result,blockers=reasons,stability=stability_report,scopes=scopes,
                model=m,checker_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    if modules:
        report.update(format=3,prior=prior,modules={name:hashlib.sha256(
            Path(extension(name).__file__).read_bytes()).hexdigest() for name in sorted(modules)})
    if lock:
        report["seal"]=digest(report)
    md=render(m,report)
    args.out.mkdir(exist_ok=False,parents=True)
    (args.out/"report.md").write_text(md,encoding="utf-8")
    out=args.out/("model.lock.json" if lock else "analysis.json")
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(result,out)
    print("legal",scopes[-1]["legal"],"reachable",len(scopes[-1]["reachable"]),"issues",len(reasons))
    if lock: print("seal",report["seal"])
    return 1 if reasons else 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError,RecursionError) as exc:
        print("输入或范围错误",exc,file=sys.stderr)
        sys.exit(2)
