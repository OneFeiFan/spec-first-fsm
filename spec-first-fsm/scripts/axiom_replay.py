"""Read-only replay of axiom evidence using the typed Python semantics, without Z3."""
from math import prod
import spec_only as core
from spec_only import require as check


def replay(r,compiled,cap=2_000_000):
    m,a=r["model"],r["audit"]
    spec=r["axioms"] or {}
    initial,inv,actions,goals,_=compiled
    dom=m["state"]
    if "seal" in r:check(a["complete"] and not a["issues"],"未完成公理审查")
    def valid(t,domain=dom):
        return (isinstance(t,dict) and set(t)==set(domain) and
                all(type(t[k])==type(v[0]) and t[k] in v for k,v in domain.items()))
    def failures(t):
        check(valid(t),"证据含有域外字段")
        return {k for k,f in inv.items() if not f(t)}
    def transition(before,op,ctx,after,rule_id):
        check(valid(before) and valid(ctx,m["context"]) and valid(after),"证据超出字段域")
        items=[x for x in actions[op] if x[0]["id"]==rule_id]
        check(len(items)==1,"操作依据不存在")
        rule,guard,post=items[0]
        check(rule["decision"]=="allow" and guard(before,ctx) and post(before,ctx,after)
              and all(after[k]==before[k] for k in before if k not in rule["writes"]),"原始写入与许可不符")
    scope=r["scopes"][-1] if r["scopes"] else None
    def prefix(path,last):
        if path is None:return
        if not path:check(initial(last) and not failures(last),"零步证据不是合法初态")
        else:
            s=scope["states"][path[0]["src"]]
            check(initial(s) and not failures(s),"前缀起点非法")
            for e in path:
                t=scope["states"][e["dst"]]
                check(s==scope["states"][e["src"]] and not failures(t),"前缀中断或目标非法")
                transition(s,e["op"],scope["contexts"][e["context"]],t,e["rule"])
                s=t
            check(s==last,"前缀未抵达指定输入")
    for item in a["filtered"]:
        check(not failures(item["source"]) and
              failures(item["after"])==set(item["violates"]) and item["violates"],"被过滤结果与公理不符")
        check(item["reachable"]==(item["prefix"] is not None),"反例缺失可达前缀")
        prefix(item["prefix"],item["source"])
        for state in [item["after"],*item["kept"]]:
            transition(item["source"],item["op"],item["context"],state,item["rule"])
        check(all(not failures(t) for t in item["kept"]),"保留的替代后继非法")
        check({k for k,(g,test,_) in goals.items() if g["kind"]=="avoid" and test(item["after"])}
              ==set(item["bad_goals"]),"禁止目标的判定不符")
    init=a["initial"]
    if "filtered" in init:
        t=init["filtered"]
        check(initial(t) and failures(t)==set(init["violates"]) and init["violates"],"初态过滤证据错误")
    for k,v in a.get("steps",{}).items():
        if "example" in v:
            t=v["example"]
            prefix(t["prefix"],t["before"])
            g=spec["steps"][k]
            hit=core.compile_pred(g["when"],{"$":dom,"@":m["context"]},"$@")
            check(hit(t["before"],t["context"]),"不属于该项独立验收的输入")
            matches=[rule for rule,guard,_ in actions[g["op"]] if guard(t["before"],t["context"])]
            check([rule["id"] for rule in matches]==t["rules"],"预期冲突依据改变")
            if t["after"] is not None:
                transition(t["before"],g["op"],t["context"],t["after"],t["rules"][0])
                test=core.compile_pred(g["post"],{"$":dom,"@":m["context"],"^":dom},"$@^")
                check(not test(t["before"],t["context"],t["after"]),"所列后继满足预期")
    result=dict(filtered_branches=len(a["filtered"]),raw_initial_filtered="filtered" in init,
                independent_cases=len(a["cases"]),enumerated=False)
    size=prod(len(v) for v in dom.values())
    work=size*(1+len(inv))*(3+len(inv)+len(a["cases"])+len(a["definitions"])+len(a["goals"]))
    if work>cap or size>50000:
        result["omitted"]="超过离线枚举预算，未重查全域无解、冲突极小性与定义唯一性"
        return result
    raw=core.universe(dom)
    bad=[failures(t) for t in raw]
    check(a["consistent"]==any(not x for x in bad),"公理的相容性与直接枚举不符")
    check((init["legal"] is not None)==any(not b and initial(s) for s,b in zip(raw,bad)),"合法初态存在性不符")
    check(("filtered" in init)==any(b and initial(s) for s,b in zip(raw,bad)),"遗漏被过滤初态")
    def explain(row,fn):
        group=[b for s,b in zip(raw,bad) if fn(s)]
        if row["status"]=="empty_in_domain":
            check(not group,"在原始域找到了声明为空的场景")
        elif row["status"]=="excluded" or "core" in row and row.get("repair"):
            conflict=set(row["core"])
            check(group and conflict and all(b&conflict for b in group),"冲突组自身可满足")
            for k in conflict:
                check(any((b&conflict)=={k} for b in group),"冲突组存在多余成员")
            fix=row["repair"]
            relax=set(fix["relax"])
            check(fn(fix["example"]) and failures(fix["example"])<=relax and
                  not any(b<relax for b in group),"放宽集合或见证不符")
        else:check(any(not b for b in group),"缺少合法状态见证")
    if "contradiction" in a:explain(a["contradiction"],lambda s:True)
    if "conflict" in init:explain(init["conflict"],initial)
    for k,v in a["invariants"].items():
        if v["kind"]=="independent":check(failures(v["without"])=={k},"单条删除见证错误")
        else:check(all(k not in b or bool(b&set(v["by"])) for b in bad),"冗余判断不成立")
    # Extension goals package several predicates together. Re-read the raw
    # target rather than treating a deadline's entire compiled tuple as one.
    for k,v in a["goals"].items():
        explain(v,core.compile_pred(m["goals"][k]["target"],{"$":dom},"$"))
    for k,v in a["cases"].items():
        g=spec["cases"][k]
        fn=core.compile_pred(g["test"],{"$":dom},"$")
        explain(v,lambda s:fn(s) and (g["kind"]!="initial" or initial(s)))
        if scope and g["kind"]=="reachable" and v["status"] in ("reachable","unreachable"):
            check(any(fn(scope["states"][i]) for i in scope["reachable"])==(v["status"]=="reachable"),
                  "独立场景的可达性记录不符")
            if v["status"]=="reachable":
                prefix(v["witness"]["steps"],v["witness"]["end"])
                check(fn(v["witness"]["end"]),"独立场景的目标错误")
    for d in a["definitions"]:
        inputs=lambda s:tuple(s[k] for k in d["inputs"])
        outputs=lambda s:tuple(s[k] for k in d["fields"])
        allowed={}
        for s,b in zip(raw,bad):
            if b&set(d["upstream"]):continue
            possible=allowed.setdefault(inputs(s),set())
            if not b&set(d["rules"]):possible.add(outputs(s))
        check(bool(allowed)==d["input_exists"] and
              any(len(a)==0 for a in allowed.values())==("no_solution" in d) and
              any(len(a)>1 for a in allowed.values())==("multiple" in d) and
              (bool(allowed) and all(len(a)==1 for a in allowed.values()))==d["total_unique"],"定义解的数量不符")
        if "no_solution" in d:check(not allowed[inputs(d["no_solution"])],"给定输入有解")
        if "multiple" in d:
            p=d["multiple"]
            pair={outputs(p["first"]),outputs(p["second"])}
            check(len(pair)==2 and pair<=allowed[inputs(p["inputs"])],"同输入双解不成立")
    result.update(enumerated=True,raw_states=size,definition_groups=len(a["definitions"]))
    return result
