"""Read-only impact selection. No project code or test command is executed."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
import build_inputs
from spec_only import require as check


def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=core.unique)


def fingerprint(root,name):
    check(core.label(name) and ":" not in name and not Path(name).anchor and ".." not in Path(name).parts,
          "只允许证据目录内的相对路径")
    p=(root/name).resolve()
    check(root in p.parents,"文件超出授权的证据目录")
    if not p.is_file():return None
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def verify(obj):
    check(obj.get("seal")==core.digest({k:v for k,v in obj.items() if k!="seal"}),"记录摘要不符")


def plan(build,root,index,evidence,graph=None):
    if graph is not None:
        build_inputs.validate(graph)
        if "adapter" in graph:
            import bundle_inputs
            check(graph["adapter"]==bundle_inputs.adapter(),"构建转换器变化，需重新核对原始记录")
    c=load(build/"contract.json")
    verify(c)
    proof=load(build/"proof/model.lock.json")
    verify(proof)
    check(c["lock"]==proof["seal"] and proof["complete"] and not proof["blockers"] and
          proof["inputs"]["model"]==hashlib.sha256((build/"model.json").read_bytes()).hexdigest(),"缺匹配的冻结证据")
    core.keys(index,"environment shared checks")
    check(core.label(index["environment"]) and isinstance(index["shared"],list)
          and isinstance(index["checks"],dict) and index["checks"],"需要环境、共享输入和有名称的验证项")
    check(isinstance(evidence,dict),"历史证据需按检查编号记录")
    cache={}
    def files(names):
        result={}
        for name in names:
            if name not in cache:cache[name]=fingerprint(root,name)
            result[name]=cache[name]
        return result
    shared=files(index["shared"])
    boundary={k:c[k] for k in ("first","states","events","effects","channels","inside","outside","kind","duties","engine")}
    for k in ("reply_check","reference"):
        if k in c:boundary[k]=c[k]
    result=dict(lock=c["lock"],environment=index["environment"],checks={},reuse=[],verify=[],unmapped=[])
    covered=set()
    for key,x in index["checks"].items():
        core.keys(x,"title rows files scope basis complete","mandatory entries")
        entries=x.get("entries",[])
        check(isinstance(entries,list) and all(map(core.label,entries)), "构建入口应为相对路径列表")
        check(core.label(key) and core.label(x["title"]) and core.label(x["basis"]) and
              type(x["complete"]) is bool and type(x.get("mandatory",False)) is bool and
              isinstance(x["rows"],list) and isinstance(x["files"],list) and
              x["scope"] in ("isolated","flow"),"每项需注明依据、覆盖、文件和验证范围")
        keys=x["rows"]
        valid=bool(keys) and set(keys)<=set(c["rows"])
        relevant={k:c["rows"].get(k) for k in keys}
        auto=None
        if graph is not None:
            auto=build_inputs.trace(graph, entries, files)
        elif "entries" in x:
            auto=dict(files=[],missing=["未提供构建快照"],digest=None)
        if x["scope"]=="flow":relevant=c["rows"]
        deps=files(x["files"])
        parts=dict(scope=core.digest(boundary),environment=core.digest(index["environment"]),
                   shared=core.digest(shared),files=core.digest(deps),mapping=core.digest(x),rules=core.digest(relevant))
        if auto is not None:
            parts["build"]=auto["digest"]
        sig=core.digest(dict(id=key,parts=parts))
        old=evidence.get(key)
        why=[]
        if auto is not None and auto["missing"]:why.append("构建依赖有缺口")
        if valid and x["complete"] and deps and not why and None not in [*deps.values(),*shared.values()]:
            covered.update(keys)
        if x.get("mandatory"):why.append("项目要求保留")
        if not x["complete"] or not valid or not deps:why.append("映射或依赖未核清")
        if None in [*deps.values(),*shared.values()]:why.append("依赖文件缺失")
        if not old:why.append("没有匹配的通过记录")
        else:
            core.keys(old,"verdict fingerprint artifact sha256","parts")
            if old["verdict"]!="pass":why.append("上次未通过")
            if old["fingerprint"]!=sig:
                names={"scope":"业务范围","shared":"共享依赖","rules":"所依赖的规则",
                       "mapping":"核对依据","files":"实现或检查文件","environment":"运行环境","build":"构建依赖"}
                diff=[names[k] for k,v in old.get("parts",{}).items() if k in parts and v!=parts[k]]
                why.append(("、".join(diff) or "条件")+"变化")
            digest=fingerprint(root,old["artifact"])
            if not digest or digest!=old["sha256"]:why.append("历史依据丢失或被改写")
        result["verify" if why else "reuse"].append(key)
        result["checks"][key]=dict(title=x["title"],parts=parts,fingerprint=sig,reasons=why)
        if "reply_check" in c:
            result["checks"][key]["claims"]={cid:sorted(set(claim["rows"])&set(keys))
                for cid,claim in c["reply_check"]["bound"].items() if set(claim["rows"])&set(keys)}
        if auto is not None:result["checks"][key]["dependencies"]=auto
    result["unmapped"]=sorted(k for k,v in c["rows"].items() if v["reachable"] and k not in covered)
    result["files"]=cache
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("build",type=Path)
    p.add_argument("index",type=Path)
    p.add_argument("--evidence",type=Path)
    p.add_argument("--graph",type=Path,help="build_inputs.py 生成的依赖快照")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    root=a.index.resolve().parent
    r=plan(a.build,root,load(a.index),load(a.evidence) if a.evidence else {},
           load(a.graph) if a.graph else None)
    lines=["# 本次验证范围","","只有范围、依赖、环境和通过证据都相符时才建议沿用。项目规定的必验项始终保留。",""]
    for kind,label in (("verify","需要核实"),("reuse","有证据可沿用")):
        lines+=["## "+label,""]
        for k in r[kind]:
            v=r["checks"][k]
            lines.append("- "+v["title"]+"　"+"，".join(v["reasons"]))
            if "dependencies" in v:
                lines.extend("  - "+msg for msg in v["dependencies"]["missing"])
        if not r[kind]:lines+=["无"]
        lines.append("")
    lines+=[f"还有 {len(r['unmapped'])} 个可达请求没有关联检查，详见 selection.json。未执行实现或测试命令。"]
    a.out.mkdir(exist_ok=False,parents=True)
    (a.out/"selection.json").write_text(json.dumps(r,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    (a.out/"selection.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    print("verify",len(r["verify"]),"reuse",len(r["reuse"]),"unmapped",len(r["unmapped"]))
    return 3 if r["unmapped"] or r["verify"] else 0


if __name__=="__main__":
    try:sys.exit(main())
    except (KeyError,OSError,ValueError,TypeError,RecursionError) as e:
        print("输入无效",e,file=sys.stderr)
        sys.exit(2)
