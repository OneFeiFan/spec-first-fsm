"""Compile an explicitly accepted decision record, prove it, then emit a scoped implementation contract."""
import argparse
import importlib.util
from pathlib import Path
import platform
import subprocess
import sys

HERE=Path(__file__).resolve().parent
if __name__=="__main__" and importlib.util.find_spec("z3") is None:
    py=Path.home()/".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if not py.exists() or py.resolve()==Path(sys.executable).resolve():sys.exit("请安装 Z3")
    sys.exit(subprocess.call([str(py),"-I","-B","-X","utf8",str(Path(__file__).resolve()),*sys.argv[1:]]))
sys.path.insert(0,str(HERE))
import z3
import reply_binding
from discover import verify,read,save,sha,answers,project_scope
from handoff import downstream,previous_basis,scope_changes
from synthesis import DENY,walk,target,effects,obligations
import spec_only as core
from spec_only import require as check


def compile_model(folder,kind,document=None,reach=()):
    record=verify(folder)
    b=read(folder/"brief.json")
    if 'derivation' in b:
        import stage_bridge
        stage_bridge.verify(b,kind,record)
    h=record["history"]
    q=record["result"]
    ref=kind=="reference"
    if ref:
        check(document and not h and not record.get("revision") and not record.get("reply_bundle")
              and q["status"]=="review" and not q["questions"] and answers([])==record["answers"],
              "只核对独立、完整且未混入项目回答的文档口径")
        blob=document.read_text(encoding="utf-8-sig")
        check(all(v["kind"]=="proposal" or (v["kind"]=="contract" and v["text"] in blob)
                  for v in b["sources"].values()),"缺少文档原句或混入个人意见")
        check(all(b["sources"][x["source"]]["kind"]=="contract" for x in b["rules"]+b["obligations"]),
              "文档核对不能把推测当成接口约定")
        check(set(reach)<=set(b["states"]),"核对目标超出文档模型")
        quote="仅按本地接口文档和列明的观测假设核对，未获产品采纳。文档摘要 "+sha(document)
    else:
        check(not document and not reach,"文档核对参数不能用于签收")
        check(h and h[-1]["op"]=="approve" and h[-1]["hash"]==record["review_hash"] and core.label(h[-1]["quote"])
              and q["status"]=="approved" and not q["questions"] and not q["stale_picks"]
              and not record["answers"]["other"] and answers(h)==record["answers"],"尚无对应整份审阅材料的明确采纳记录")
        check(h[-1].get("scope","demo")==kind,"本次采纳的适用范围不符。教学及未标明范围的记录不能生成项目合同")
        quote=h[-1]["quote"]
        if kind=="project":project_scope(record,quote)
    table=q["fixed"]
    paths=walk(b,table)
    check(set(table)=={s+"."+e for s in paths for e in b["events"]},"已确定的行为与可达域不一致")
    check(core.digest(table) in q["witnesses"],"最终行为缺少可重放的来源")
    duties=obligations(b,record["answers"])
    if ref:
        supplied={row["at"]+"."+row["on"]:row["result"] for row in b["rules"]}
        check(all(supplied.get(k)==code for k,code in table.items()),"每一格须有对应的文档来源")
        duties=duties+[dict(kind="reach",value=state,source="audit") for state in reach]
    trace=reply_binding.ready(record,b,duties)
    check(duties,"先独立列出至少一项可检验的业务义务，再申请证明")
    title="仅作接口文档核对" if ref else "仅供教学" if kind=="demo" else "已采纳的业务规则"
    sources={"S0":dict(kind="contract",text=title+"。"+quote+" 对应审阅页 "+record["review_hash"])}
    for i,row in enumerate(b["sources"].values(),1):
        sources[f"S{i}"]=dict(kind="contract" if row["kind"]=="proposal" else row["kind"],
                              text=(("核对前提，非文档承诺。 " if ref else "整表采纳时同时确认的提议。 ") if row["kind"]=="proposal" else "")+row["text"])
    once=sorted({v["value"] for v in duties if v["kind"]=="once"})
    channels={key:"count_"+str(i) for i,key in enumerate(once)}
    markers=sorted({e+"."+table[s+"."+e] for e in b["events"] for s in paths if table[s+"."+e]!=DENY})
    state=dict(stage=list(b["states"]),receipt=["none",*markers])
    state.update({k:[0,1,2] for k in channels.values()})
    start=["and",["eq","$stage",b["initial"]],["eq","$receipt","none"],
           *[["eq","$"+v,0] for v in channels.values()]]
    model=dict(name=title+" · "+b["name"],version=b["version"],
               scope=dict(inside=b["inside"],outside=b["outside"]),sources=sources,
               relations={"R0":{"meaning":"每次处理一笔，保留上次成功回执。计数 2 表示至少两次。","vars":list(state),"from":list(sources)}},
               state=state,context={},initial={"from":["S0"],"test":start},invariants={},operations={},goals={},questions=[],
               finite_reason="审阅确认的一笔有限阶段与事件集合。不可达来源的请求在入口拒绝，实际并发与失败时长另行建模。")
    contract=dict(kind=kind,round=record["seal"],review=record["review_hash"],approval=None if ref else quote,
                  inside=b["inside"],outside=b["outside"],first=b["initial"],states=b["states"],
                  events={e:v["action"] for e,v in b["events"].items()},effects=b["effects"],
                  duties=duties,channels=channels,rows={},paths=paths,remaining_risks=dict(
                  repeats=q["repeats"],orders=q["order_changes"],lost_goals=q.get("lost_goals",[])))
    for i,o in enumerate(duties,1):
        v=o["value"]
        what=o["kind"]
        if what=="once":
            msg="同一笔最多一次 · "+b["effects"][v]
            goal="avoid"
            pred=["eq","$"+channels[v],2]
        else:
            goal=what
            msg=("存在一条路径到达 " if goal=="reach" else "禁止到达 ")+b["states"][v]
            pred=["eq","$stage",v]
        source=f"O{i}"
        sources[source]=dict(kind="contract",text=msg,requires=[goal])
        model["goals"][f"G{i}"]={"kind":goal,"target":pred,"from":[source]}
    for j,(e,event) in enumerate(b["events"].items()):
        op="op_"+e
        rules=model["operations"][op]=[]
        for i,s in enumerate(b["states"]):
            cell=s+"."+e
            code=table.get(cell,DENY)
            allow=code!=DENY
            tag=f"B{j}_{i}"
            item={"id":tag,"decision":"allow" if allow else "deny","from":["R0"],
                  "when":["eq","$stage",s]}
            if s in paths:
                outcome=event["outcomes"][code]
                check(s in outcome.get("at",b["states"]),"已选结果不适用于当前阶段")
                dest=target(b,s,e,code)
                emit=effects(b,e,code)
                text=outcome["text"]
            else:
                dest,emit,text=s,[],"拒绝域外入口，核对数据来源"
            if allow:
                marker=e+"."+code
                post=["and",["eq","^stage",dest],["eq","^receipt",marker]]
                writes=["stage","receipt"]
                for key in sorted(set(emit)&set(once)):
                    field=channels[key]
                    writes.append(field)
                    post.append(["or",["and",["eq","$"+field,0],["eq","^"+field,1]],
                                      ["and",["gt","$"+field,0],["eq","^"+field,2]]])
                item.update(post=post,writes=writes,effect="either")
            rules.append(item)
            contract["rows"][cell]=dict(at=s,on=e,op=op,rule=tag,reachable=s in paths,code=code,
                                        decision=item["decision"],text=text,to=dest,emit=emit)
    if ref:contract["reference"]=dict(document=sha(document),scope=quote,reach=list(reach))
    if trace:
        contract['reply_check']=trace
        for row in trace['bound'].values():
            ref='S'+str(list(b['sources']).index(row['source'])+1)
            for goal in row['goals']:
                refs=model['goals'][goal]['from']
                if ref not in refs:refs.append(ref)
    if 'derivation' in b:
        contract['stage_certificate']=core.digest(b['derivation'])
        stage_bridge.verify(b,kind,record,contract)
    return model,contract


def engine(derived=False):
    modules=("spec_only","prove","prior","symbolic","proof_base","proof_matrix","proof_product","axiom_audit",
             "synthesis","discover","build_contract","handoff","reply_review")
    modules+=("reply_binding",)
    if derived:
        import stage_bridge
        modules+=tuple(stage_bridge.MODULES)
    return dict(python=platform.python_version(),z3=z3.get_version_string(),platform=sys.platform,
                files={k:sha(HERE/(k+".py")) for k in modules})


def verified(folder):
    c=read(folder/"contract.json")
    check(c["seal"]==core.digest({k:v for k,v in c.items() if k!="seal"}),"开发交接记录被改动")
    if "impact_sha256" in c:
        check(sha(folder/"impact.json")==c["impact_sha256"],"上次变更影响表与合同不符")
    p=read(folder/'proof/model.lock.json')
    check(p["seal"]==c["lock"]==core.digest({k:v for k,v in p.items() if k!="seal"}) and p["format"]==6
          and p["complete"] and p["audit"]["complete"] and not p["blockers"] and not p["audit"]["issues"]
          and p["inputs"]["model"]==sha(folder/"model.json"),"旧证明和输入不匹配")
    check(all(c["engine"]["files"].get(k)==v for k,v in p["modules"].items()),"旧证明的脚本来源不符")
    return c


def equivalence(c,r):
    """Check every reachable request, including self-loops and observable receipts."""
    s=r["scopes"][-1]
    seen=set()
    live=set(s["reachable"])
    byname={"op_"+e:e for e in c["events"]}
    for row in s["matrix"]:
        if row["src"] not in live:continue
        old=s["states"][row["src"]]
        e=byname[row["op"]]
        key=old["stage"]+"."+e
        x=c["rows"][key]
        seen.add(key)
        check(row["decision"]==x["decision"] and row["rules"]==[x["rule"]],"编译前后许可不一致")
        if x["decision"]=="deny":
            check(not row["targets"],"拒绝产生了成功写入")
        else:
            expected={**old,"stage":x["to"],"receipt":e+"."+x["code"]}
            for fx,field in c["channels"].items():
                if fx in x["emit"]:expected[field]=min(2,old[field]+1)
            check(len(row["targets"])==1 and s["states"][row["targets"][0]]==expected,"回执、效果或目标阶段不一致")
    check(seen=={k for k,x in c["rows"].items() if x["reachable"]},"确认表未完全覆盖")
    return len(seen)


def compare(old,new):
    source=dict(new_lock=new["lock"],new_round=new["round"])
    if not old:return dict(**source,mode="first",direct=sorted(new["rows"]),downstream=[],untouched=[],retired=[])
    # Never narrow implementation work on a changed abstraction or proof environment.
    full=scope_changes(previous_basis(old),new)
    rows=[old["rows"],new["rows"]]
    keys=set(rows[0])|set(rows[1])
    # A changed rule number invalidates evidence indexed by that number.
    direct={k for k in keys if core.canonical(rows[0].get(k))!=core.canonical(rows[1].get(k))}
    tail=keys-direct if full else downstream(*rows,direct)
    changes=[]
    for k in sorted(direct):
        x=rows[0].get(k)
        y=rows[1].get(k)
        changes.append(dict(key=k,before=x,after=y,old_path=old["paths"].get(k.split(".")[0]),
                            new_path=new["paths"].get(k.split(".")[0])))
    retired=set(rows[0])-set(rows[1])
    return dict(**source,mode="review_scope" if full else "delta",scope_changes=full,
                direct=sorted(direct-retired),retired=sorted(retired),
                downstream=sorted(tail),untouched=sorted(keys-direct-tail),changes=changes,
                old_lock=old["lock"],old_contract=old["seal"])


def guide(c,impact):
    if c["kind"]=="reference":
        return "\n".join(["# 文档核对范围","",c["reference"]["scope"],"",c["inside"],"排除　"+c["outside"],
            "仅固定本次比较的前提，不能作为项目开发授权。接口调用和实际返回值需要另行取证。",""])
    name="教学交接，不用于真实项目" if c["kind"]=="demo" else "已采纳的有限业务约定"
    lines=["# 开发交接","",name,"",c["inside"],"","未覆盖　"+c["outside"],"",
           "## 这次先看哪里",""]
    if c["proof_reused"]:
        lines+=["原模型、采纳记录、运行环境及检查程序摘要一致，复用既有规范证明。"]
    if impact["mode"]=="first":lines+=["首次交接。按下方操作表实现，逐项标明实现证据。"]
    elif impact["mode"]=="review_scope":lines+=["边界、环境有变或旧版缺少绑定依据，先复核全部请求。不能据局部差异缩减验证。"]
    else:
        lines+=[f"直接变化 {len(impact['direct'])} 项，旧路径和新路径的下游合计另有 {len(impact['downstream'])} 项。"]
    changes=impact.get("changes",[])
    if any(d["before"] and d["after"] and d["before"]["rule"]!=d["after"]["rule"] for d in changes):
        lines+=["规则编号有变。请按请求编号核对 impact.json 中的全部新旧规则号，重新映射实现位置和验证证据。"]
    for d in changes[:8]:
        old=d["before"]
        new=d["after"]
        if old and new:
            if old["rule"]!=new["rule"]:
                lines.append(f"- {d['key']} 的规则号由 {old['rule']} 改为 {new['rule']}。")
            if old["text"]!=new["text"]:
                lines.append("- "+c["states"][new["at"]]+"，"+c["events"][new["on"]]+"。原先“"+old["text"]+"”，现在“"+new["text"]+"”。")
    lines+=["","## 对外承诺",""]
    for g in c["duties"]:
        label=c["effects"][g["value"]] if g["kind"]=="once" else c["states"][g["value"]]
        lines.append("- "+{"once":"同一笔至多一次　","reach":"有路径到达　","avoid":"不可到达　"}[g["kind"]]+label)
    lines+=["","## 操作与写入","",
            "| 当前阶段 | 收到请求 | 必须处理为 | 下一阶段 | 对外效果 | 规则 |",
            "|---|---|---|---|---|---|"]
    for row in c["rows"].values():
        if not row["reachable"]:continue
        fx="、".join(c["effects"][k] for k in row["emit"]) or "无"
        fields=[c["states"][row["at"]],c["events"][row["on"]],row["text"],c["states"][row["to"]],fx,row["rule"]]
        lines.append("| "+" | ".join(f.replace("|","\\|").replace("\n"," ") for f in fields)+" |")
    lines+=["","## 接入实现后只补必要证据","",
            "1. 将实际入口、写入位置和拒绝路径映射到规则编号。根据 impact.json 先看直接变化，再看受到旧路径或新路径影响的操作。不可达的外部输入按审阅约定拒绝并查明来源。",
            "2. 独立抽取实现观察，用 compare_edges.py 对照 proof/model.lock.json。阶段、回执和计数是逻辑投影，不要求产品照搬存储结构。拒绝应保持原状态。",
            "3. 状态机证明涵盖已声明的原子操作。真实并发、外部副作用、消息重试、存档恢复、计时或性能超出范围时，补查对应的实现证据或最小验证。",
            "4. 当前没有核实项目代码、共享依赖和运行环境。只有这些条件及原证据都未变化时才复用既有实现验证。这里没有自动取消任何项目测试。"]
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("round",type=Path)
    p.add_argument("--kind",required=True,choices=("demo","project","reference"))
    p.add_argument("--document",type=Path)
    p.add_argument("--reach",action="append",default=[])
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--previous",type=Path)
    p.add_argument("--ms",type=int,default=30000)
    a=p.parse_args()
    check(not a.out.exists() and a.ms>0,"请提供新目录和正数时间预算")
    m,c=compile_model(a.round,a.kind,a.document,a.reach)
    old=verified(a.previous) if a.previous else None
    a.out.mkdir(parents=True,exist_ok=False)
    model=a.out/"model.json"
    save(model,m)
    c.update(engine=engine("stage_certificate" in c),model_hash=sha(model),proof_reused=False)
    dest=a.out/"proof"
    if old and all(c[k]==old[k] for k in ("engine","model_hash","kind","round","review")):
        dest.mkdir()
        (dest/"model.lock.json").write_bytes((a.previous/"proof/model.lock.json").read_bytes())
        c["proof_reused"]=True
    else:
        run=subprocess.run([sys.executable,"-B","-I","-X","utf8",HERE/"prove.py",model,
                            "--out",dest,"--ms",str(a.ms),"--freeze"])
        if run.returncode:return run.returncode
    proof=read(dest/"model.lock.json")
    c["lock"]=proof["seal"]
    check(c["lock"]==core.digest({k:v for k,v in proof.items() if k!="seal"}) and not proof["blockers"]
          and proof["inputs"]["model"]==sha(model),"冻结证明与当前模型不符")
    c["verified_requests"]=equivalence(c,proof)
    impact=compare(old,c)
    save(a.out/"impact.json",impact)
    c["previous"]=previous_basis(old) if old else None
    c["impact_sha256"]=sha(a.out/"impact.json")
    c["seal"]=core.digest(c)
    save(a.out/"contract.json",c)
    (a.out/"development.md").write_text(guide(c,impact),encoding="utf8")
    print(c["verified_requests"],"requests",impact["mode"],"reused",c["proof_reused"])
    return 0


if __name__=="__main__":
    try:sys.exit(main())
    except (KeyError,ValueError,IndexError,OSError,TypeError,RecursionError) as exc:
        print("无法交接",exc,file=sys.stderr)
        sys.exit(2)
