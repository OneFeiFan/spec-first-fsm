"""Project full finite certificates to the observations available to one decision maker."""
import argparse
from collections import deque
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as need
from contrast import Matrix, name, read, sha


def matches(row, where):
    return all(k in row and core.canonical(row[k])==core.canonical(v) for k,v in where.items())


def project(file):
    b=read(file)
    core.keys(b,"name scenario actions policies observe", "evidence omitted notes")
    cache,worlds,refs={},{},{}
    acts={}
    for k,x in b["actions"].items():
        core.keys(x,"op input text reply")
        core.keys(x["reply"],"allow deny")
        need(isinstance(x["input"],dict) and all(map(core.label,x["reply"].values())),
             "需明确固定的可控输入和实际可见的回执。看不到判定时用相同文字")
        acts[k]=x["text"]
    omitted=b.get("omitted",{})
    need(isinstance(omitted,dict) and all(map(core.label,omitted.values())),"范围外动作必须注明理由")
    seen_initial=set()
    for wid,ref in b["policies"].items():
        core.keys(ref,"file sha256 initial history class","before")
        path=(file.parent/ref["file"]).resolve()
        need(path.is_relative_to(file.parent.resolve()) and path.suffix==".json","只接受材料目录内的矩阵")
        if path not in cache:
            raw=read(path)
            cache[path]=(sha(path),Matrix(raw),raw["inputs"])
        digest,m,origin=cache[path]
        need(digest==ref["sha256"],"矩阵与材料摘要不符")
        need(set(omitted).isdisjoint(x["op"] for x in b["actions"].values())
             and set(omitted)|{x["op"] for x in b["actions"].values()}==m.ops,"必须交代所有业务入口")
        contexts={ctx:json.loads(ctx) for ctx in m.contexts}
        action_contexts={}
        for k,x in b["actions"].items():
            action_contexts[k]=[ctx for ctx,c in contexts.items() if matches(c,x["input"])]
            need(action_contexts[k],"不存在所指定的上下文")
        for op in m.ops-set(omitted):
            for ctx in contexts:
                need(sum(ctx in action_contexts[k] for k,x in b["actions"].items() if x["op"]==op)==1,
                     "可控输入重叠或有遗漏")
        def view(i):
            return tuple(mapping[name(m.states[i][k])] for k,mapping in b["observe"].items())
        origins=[i for i in m.initial if matches(m.states[i],ref["initial"])]
        need(origins,"没有符合条件的初态")
        # Move forward through an explicitly hypothesized, unobserved history.
        # Preserve every possible outcome, including hidden contexts and denials.
        before=ref.get("before",[])
        need(isinstance(before,list),"前史应按顺序写入操作和已知输入")
        for event in before:
            core.keys(event,"op input")
            need(event["op"] in m.ops and isinstance(event["input"],dict),"未定义的前史事件")
            target=set()
            for ctx,c in contexts.items():
                if not matches(c,event["input"]):continue
                for i in origins:
                    row=m.rows[i,event["op"],ctx]
                    if row["decision"]=="allow" and row["targets"]:
                        target.update(row["targets"])
                    elif row["decision"]=="deny" and not row["targets"]:target.add(i)
                    else:raise ValueError("前史有未决操作")
            need(target,"前史输入超出上下文")
            origins=sorted(target)
        seen_initial.update(view(i) for i in origins)
        need(len(seen_initial)==1,"最初可见的信息已有区别，请按初始观察分组")
        table,pending={},deque(origins)
        while pending:
            i=pending.popleft()
            if str(i) in table:continue
            table[str(i)]=out={}
            for k,x in b["actions"].items():
                obs=out[k]={}
                for ctx in action_contexts[k]:
                    row=m.rows[i,x["op"],ctx]
                    if row["decision"]=="allow" and row["targets"]:
                        targets=row["targets"]
                    elif row["decision"]=="deny" and not row["targets"]:
                        targets=[i]
                    else:
                        raise ValueError("请求未决，不能转成某种可见结果")
                    for j in targets:
                        labels=[x["reply"][row["decision"]],*view(j)]
                        need(all(core.label(v) and " ｜ " not in v for v in labels),
                             "观察文本应完整且不得包含字段分隔符")
                        obs.setdefault(" ｜ ".join(labels),set()).add(str(j))
                        if str(j) not in table:pending.append(j)
                out[k]={t:sorted(v) for t,v in obs.items()}
        worlds[wid]={"class":ref["class"],"history":ref["history"],
                     "start":list(map(str,origins)),"table":table}
        refs[wid]=dict(digest=digest, proof_inputs=origin, initial=origins, blockers=m.notes,before=before)
    return dict(name=b["name"],scenario=b["scenario"],actions=acts,worlds=worlds,
                evidence=b.get("evidence",{}),notes=b.get("notes",""),
                provenance=dict(sources=refs,adapter=sha(Path(__file__)),spec=core.digest(b),
                                omitted=omitted,initial_observation=list(next(iter(seen_initial)))))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mapping",type=Path)
    ap.add_argument("--out",required=True,type=Path)
    args=ap.parse_args()
    try:
        answer=project(args.mapping.resolve())
        with args.out.open("x",encoding="utf8") as stream:
            json.dump(answer,stream,indent=2,ensure_ascii=False)
            stream.write("\n")
        print("policies",len(answer["worlds"]))
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        print("输入无效",exc,file=sys.stderr)
        sys.exit(2)
