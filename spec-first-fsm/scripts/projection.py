"""Check the observable behavior of each instance against its own local contract."""
from collections import Counter
import json


def prepare(c,g,actions,dom):
    c.keys(g,"kind from local views")
    m=g["local"]
    c.require(isinstance(m,dict) and isinstance(m.get("goals"),dict) and
              all(isinstance(h,dict) and h.get("kind") not in c.EXTENSIONS for h in m["goals"].values()),
              "单片要用独立的基本模型，不能递归组合")
    compiled=c.prepare(m)
    c.require(isinstance(g["views"],dict) and len(g["views"])>=2,"至少两个观察对象")
    parsed={}
    for name,v in g["views"].items():
        c.keys(v,"select state inputs operations")
        fields=v["state"]
        c.require(name.isidentifier() and isinstance(fields,dict) and set(fields)==set(m["state"])
                  and set(fields.values())<=set(dom["$"]) and len(fields)==len(set(fields.values())),
                  "局部字段映射不完整或有别名")
        for small,big in fields.items():
            c.require(c.canonical(sorted(m["state"][small]))==c.canonical(sorted(dom["$"][big])),
                      "局部与组合字段值域不同")
        ops=v["operations"]
        c.require(isinstance(ops,dict) and set(ops)==set(actions)
                  and set(ops.values())==set(m["operations"]), "必须完整映射组合操作和局部操作")
        inputs=v["inputs"]
        c.require(isinstance(inputs,dict) and set(inputs)==set(m["context"]),"缺少局部输入")
        for field,spec in inputs.items():
            c.keys(spec,"field values")
            key=spec["field"]
            c.require(key in dom["@"] and isinstance(spec["values"],list)
                      and len(spec["values"])==len(dom["@"][key])
                      and {c.canonical(z) for z in spec["values"]}=={c.canonical(z) for z in m["context"][field]},
                      "按完整输入域顺序提供全部角色映射")
        parsed[name]=c.compile_pred(v["select"],dom,"@")
    return compiled,parsed,dom["@"]


def evaluate(c,g,compiled,states,contexts,matrix,forward,starts,adj,cap):
    model,select,domains=compiled
    m=g["local"]
    base=[c.analyze(scope,model,cap) for scope in model[-1]]
    local=base[-1]
    issues=list(m["questions"])+c.grounding(m)
    if any(v["problems"] for v in base) or (len(base)>1 and c.stability(*base)["changed"]):
        issues.append("局部规范本身未通过")
    result=dict(kind="projection",issues=issues,local=local,views={},witness=None)
    if issues:
        return result
    def index(values):
        return {c.canonical(v):i for i,v in enumerate(values)}
    ls,lc=index(local["states"]),index(local["contexts"])
    table={(r["src"],r["context"],r["op"]):r for r in local["matrix"] if r["src"] in local["reachable"]}
    c.require(len(matrix)*len(select)<=cap,"组合观察超过预算")
    owners=[]
    for ctx in contexts:
        ids=[k for k,f in select.items() if f({},ctx)]
        c.require(len(ids)==1,"每个请求必须明确属于一个对象，不能漏选或重叠")
        owners.append(ids[0])
    for name,v in g["views"].items():
        projected=[{k:s[src] for k,src in v["state"].items()} for s in states]
        ids=[ls.get(c.canonical(p)) for p in projected]
        cids=[lc.get(c.canonical({k:spec["values"][domains[spec["field"]].index(ctx[spec["field"]])]
              for k,spec in v["inputs"].items()})) for ctx in contexts]
        seen=set()
        counts=Counter()
        if {ids[i] for i in starts}!=set(local["initial"]):
            issues.append(name+" 初态投影不同")
        for row in matrix:
            i,j,op=row["src"],row["context"],row["op"]
            if i not in forward:
                continue
            dest={ids[t] for t in row["targets"]}
            own=owners[j]==name
            ref=None
            if row["decision"] not in ("allow","deny") or (row["decision"]=="allow" and not dest):
                label="未决"
            elif ids[i] not in local["reachable"]:
                label="前态超出局部可达域"
            elif not own:
                label="其他对象干扰" if dest-{ids[i]} else "无干扰"
            else:
                key=ids[i],cids[j],v["operations"][op]
                ref=table.get(key)
                if ref is None:
                    label="缺映射"
                else:
                    seen.add(key)
                    label=("许可不同" if row["decision"]!=ref["decision"] else
                           "后继集合不同" if dest!=set(ref["targets"]) else "吻合")
            counts[label]+=1
            if label in ("吻合","无干扰"):
                continue
            path=c.trace(forward,i)
            if not result["witness"] or len(path)<len(result["witness"]["prefix"]):
                result["witness"]=dict(view=name,kind=label,prefix=path,before=states[i],local=projected[i],
                    op=op,context=contexts[j],expected=ref["decision"] if ref else "核查投影或保持条件",
                    actual=row["decision"],actual_targets=[projected[z] for z in row["targets"]],
                    expected_targets=[local["states"][z] for z in ref["targets"]] if ref else [],
                    rules=row["rules"],local_rules=ref["rules"] if ref else [])
        missing=set(table)-seen
        result["views"][name]=dict(counts=dict(counts),missing=len(missing),example=sorted(missing)[:1])
        if missing:
            issues.append(name+" 缺少可达局部请求的对应观察")
    if result["witness"]:
        issues.append("组合与单片的许可、后继或隔离性不符")
    return result


def render(k,q,s,step):
    local=q["local"]
    lines=[f"- {k}　单片有 {len(local['reachable'])} 个可达状态，组合有 {len(s['reachable'])} 个。"]
    for name,v in q["views"].items():
        lines.append(f"  - {name}　"+ "，".join(a+" "+str(b) for a,b in v["counts"].items())+
                     f"，没有组合对应的局部请求 {v['missing']} 个。")
    w=q["witness"]
    if w:
        lines.append("  - 最短差异　"+"，".join([step(e) for e in w["prefix"]]+
                      [w["op"]+" "+json.dumps(w["context"],ensure_ascii=False)]))
        lines.append("  - "+w["view"]+" · "+w["kind"]+"。局部 "+w["expected"]+"，组合 "+w["actual"]+
                     "。此前的组合状态为 `"+json.dumps(w["before"],ensure_ascii=False)+"`。")
    return lines
