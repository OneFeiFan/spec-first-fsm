"""Start a new observer after a restart. Derive incompatible histories from a complete proof."""
from collections import defaultdict,deque
from pathlib import Path
import argparse
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from contrast import Matrix,read,sha
from belief_matrix import matches
from spec_only import canonical,keys,label,require


def prefix(m):
    todo=deque(m.initial)
    prev={i:None for i in m.initial}
    while todo:
        i=todo.popleft()
        for op in sorted(m.ops):
            for ctx in m.contexts:
                row=m.rows[i,op,ctx]
                if row["decision"]=="deny" and not row["targets"]:continue
                require(row["decision"]=="allow" and row["targets"],"存在未决来源，不可推断完整历史")
                for j in row["targets"]:
                    if j not in prev:
                        prev[j]=dict(src=i,op=op,input=json.loads(ctx),dst=j)
                        todo.append(j)
    return prev


def build(mapping):
    b=read(mapping)
    keys(b,"name premise file sha256 when visible classes evidence blocked operations")
    path=(mapping.parent/b["file"]).resolve()
    require(mapping.parent in path.parents and path.suffix==".json" and sha(path)==b["sha256"],
            "缺少匹配的同版证明")
    data=read(path)
    m=Matrix(data)
    prev=prefix(m)
    require(set(prev)==set(data["scopes"][-1]["reachable"]),"可达集合不匹配")
    require(isinstance(b["when"],dict) and set(b["when"])<=set(b["visible"]),
            "不能用恢复人员看不见的信息筛选恢复起点")
    require(b["blocked"] and set(b["blocked"])<=m.ops,"需要声明实际暂停的操作")
    require(set(b["operations"])==m.ops and all(map(label,b["operations"].values())),"缺少业务动作说明")
    for ev in b["evidence"].values():
        keys(ev,"basis action fields")
        require(ev["fields"] and all(map(label,(ev["basis"],ev["action"]))),"需要声明补证前提")
    groups=defaultdict(list)
    examples={}
    for i in prev:
        state=m.states[i]
        if not matches(state,b["when"]):continue
        names=[x["class"] for x in b["classes"] if matches(state,x["where"])]
        require(len(names)==1,"每个恢复状态必须有且只有一个实际归属分类")
        for op in b["blocked"]:
            for ctx in m.contexts:
                require(m.rows[i,op,ctx]["decision"]=="deny",f"存在未暂停的操作 {op}，状态 {i}")
        seen={f:state[f] for f in b["visible"]}
        steps=[]
        j=i
        while prev[j] is not None:
            steps.append(prev[j])
            j=prev[j]["src"]
        steps.reverse()
        key=canonical(seen)
        groups[key].append(i)
        examples[i]=dict(actual=names[0],initial=j,steps=steps,observed=seen,hidden=state)
    require(groups,"没有可达的恢复起点")
    require("inspect" not in b["evidence"],"补证编号与基础查询重复")
    cases={}
    for key,ids in sorted(groups.items()):
        if len({examples[i]["actual"] for i in ids})<2:continue
        study=dict(name=b["name"],scenario=b["premise"],worlds={},
                   actions={"inspect":"复查柜台现存的同一批记录"},
                   evidence={},provenance=dict(proof=b["sha256"],mapping=sha(mapping),visible=json.loads(key),
                                               blockers=m.notes))
        for k,ev in b["evidence"].items():
            study["actions"][k]=ev["action"]
            study["evidence"][k]=ev["basis"]
        for i in ids:
            e=examples[i]
            history=" → ".join([b["operations"][x["op"]] for x in e["steps"]])
            reply={"inspect":{"没有新增信息":["s"]}}
            for k,ev in b["evidence"].items():
                value=canonical({f:m.states[i][f] for f in ev["fields"]})
                reply[k]={value:["s"]}
            study["worlds"][str(i)]={"class":e["actual"],"history":history+"。实际为"+e["actual"]+"。",
                                     "start":["s"],"table":{"s":reply}}
        cases["cut-"+str(min(ids))]=study
    return dict(mapping=sha(mapping),groups=dict(groups),histories=examples,
                pending=list(cases),checked_blocked=b["blocked"]),cases


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mapping",type=Path)
    ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    try:
        report,cases=build(args.mapping.resolve())
        args.out.mkdir(exist_ok=False,parents=True)
        for k,data in dict(cases,report=report).items():
            (args.out/(k+".json")).write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
        print(len(report["histories"]),"starts",len(report["groups"]),"observations",len(cases),"ambiguous")
    except (ValueError,TypeError,IndexError,KeyError,OSError,AttributeError) as exc:
        print("无法分析恢复界面",exc,file=sys.stderr)
        sys.exit(2)
