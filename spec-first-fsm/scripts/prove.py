"""Unbounded finite proofs. No application inputs or bounded fallback."""
import argparse
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
if __name__=="__main__" and importlib.util.find_spec("z3") is None:
    py=Path.home()/".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if not py.exists() or py.resolve()==Path(sys.executable).resolve():
        sys.exit("需要 z3-solver，请使用已安装求解器的 Python 启动")
    sys.exit(subprocess.call([str(py),"-I","-B","-X","utf8",str(Path(__file__).resolve()),*sys.argv[1:]]))

sys.path.insert(0,str(HERE))
import z3 as z
import spec_only as core
import axiom_audit as axioms
import proof_matrix as matrix
import proof_product as product
from proof_base import Budget, Unproved, need


def load(path):
    data=path.read_bytes()
    return json.loads(data.decode("utf-8-sig"),object_pairs_hook=core.unique),hashlib.sha256(data).hexdigest()


def solve(report,budget,cap):
    m=report["model"]
    reasons=report["blockers"]
    checks=core.prepare(m)
    reasons.extend(m["questions"])
    reasons.extend(core.grounding(m))
    extended={g["kind"] for g in m["goals"].values()} & core.EXTENSIONS
    if report["prior"] is not None:
        reasons.extend(core.extension("prior").verify(report["prior"],m))
    elif extended:
        reasons.append("扩展目标需要独立的业务记录，使用 --prior 绑定原句和预期")
    modules=extended|{"prove","prior","spec_only","symbolic","proof_base","proof_product","proof_matrix","axiom_audit"}
    report["modules"]={name:hashlib.sha256((HERE/(name+".py")).read_bytes()).hexdigest() for name in sorted(modules)}
    report["checker_sha256"]=report["modules"]["prove"]
    audit=axioms.Audit(m,report["axioms"],budget,report.setdefault("audit",{}))
    if not audit.static():
        report["inconsistent_start"]=True
        return
    if report["backend"]=="product":
        proof=report["product"]=product.prove(m,report["profile"],budget)
        reasons.extend(proof["issues"])
        audit.finish(product=proof)
        if report["query"] is not None:
            q=report["query"]
            core.keys(q,"kind target","depth")
            need(q["kind"]=="state","附加诊断只接受状态谓词")
            probe=report["diagnostic"]=product.query_state(m,proof,q["target"],budget)
            need("inevitable_from_initial" in probe,"未找到全程避开诊断目标的见证，不能判定必然性")
        report["domain"]="exact_reachable"
    else:
        need(report["query"] is None,"矩阵模式请将诊断目标写入独立模型")
        report["domain"]="all_legal"
        for scope in checks[-1]:
            budget.left()
            raw=math.prod(len(d) for d in scope[1].values())
            cells=raw*math.prod(len(d) for d in scope[2].values())*sum(map(len,m["operations"].values()))
            need(cells<=cap,"矩阵超过枚举预算，保留交界条件后分解或提供适用的 --profile")
            try:
                s=core.analyze(scope,checks,cap)
            except ValueError as exc:
                if "预算" in str(exc):raise Unproved(str(exc)) from exc
                raise
            report["scopes"].append(s)
            reasons.extend(f"{s['scope']} · {kind} × {num}" for kind,num in s["problems"].items())
            if s["scope"]=="full":audit.finish(s=s)
            certificate=matrix.certify_relation(m,scope,s,budget)
            s["certificate"]=certificate
            games=s["games"]={}
            if s["scope"]=="full":
                h=s["halt"]=matrix.halt(s,budget)
                if report["require_stop"] and not h["all_stop"]:
                    reasons.append("存在无限获准执行，违反另列的停机要求")
                for k,g in m["goals"].items():
                    if g["kind"] in ("progress","recover","deadline"):
                        games[k]=matrix.game(s,g,s["goals"][k],budget)
        if len(report["scopes"])==2:
            stable=report["stability"]=core.stability(*report["scopes"])
            if stable["changed"]:reasons.append("扩域后原有判定或后继改变")
    budget.left()
    report["complete"]=True


def render(r):
    m=r["model"]
    if not r["complete"]:
        title="# 公理或初始条件冲突" if r.get("inconsistent_start") else "# 本次未能完成证明"
        return "\n".join([title,"",r["result"],""]+["- "+v for v in r["blockers"]])+"\n"
    if r["backend"]=="matrix":
        out=[core.render(m,r),"## Z3 核对","","已核对合法状态、初态、全部请求及后继的双向等价和正向可达集合。",""]
        if r.get("audit",{}).get("filtered") or "filtered" in r.get("audit",{}).get("initial",{}):
            out.append("以下策略与终止结论只适用于过滤后的候选关系。原规则尚未通过审查。")
        h=r["scopes"][-1]["halt"]
        out.append((f"整个流程最迟 {h['upper']} 步停止。" if h["all_stop"] else
                    "存在无限获准执行。循环入口及重复步骤见 scopes 最后一项的 halt。")+
                   ("已将必停作为额外冻结要求。" if r["require_stop"] else "整体停机仅作附加诊断。"))
        out.append("")
        def path(edges):
            if not edges:return "初态"
            return " → ".join(f"#{e['src']} {e['op']}[输入 {e['context']}] #{e['dst']}" for e in edges)
        if not h["all_stop"]:
            out+=["进入循环　"+path(h["prefix"]),"","反复执行　"+path(h["cycle"]),""]
        elif h["upper"]<=12:
            out+=["最长执行　"+path(h["longest"]),""]
        for k,g in r["scopes"][-1]["games"].items():
            def show(i):
                x=g["bounds"][i]
                return "无有限保证" if x is None else str(x)+g["unit"]
            out.append(f"- {k}　存在路径 {show('possible')}，可控策略 {show('strategy')}，所有获准执行 {show('inevitable')}。")
            for i,row in list(g["policy"].items())[:6]:
                choose="，选 "+core.canonical(row["choose"]) if row["choose"] else ""
                out.append(f"  - 状态 #{i} 选 {row['op']}"+choose)
            if len(g["policy"])>6:out.append("  - 完整策略见同目录 JSON 的 games。")
    else:
        p=r["product"]
        c=p["closure"]
        out=["# "+m["name"],"",r["result"],"",m["scope"]["inside"],"","范围外　"+m["scope"]["outside"],
             "","## 原始目标",""]
        for k,g in p["goals"].items():
            msg="满足" if g["ok"] else "违反"
            text=f"- {k}　{msg}。"
            if g["witness"]:
                ops=[e["op"] for e in g["witness"]["steps"]]
                text+=f"最短 {len(ops)} 步。"+" → ".join(ops[:10])+(" …" if len(ops)>10 else "")
            out.append(text)
        out+=["","## 独立附加的收尾要求","",r["profile"]["basis"],"",r["profile"]["protocol"],""]
        for k,g in p["games"].items():
            u=g["inevitable"]
            if u.get("loop"):
                w=u["loop"]
                ops=[e["op"] for e in w["steps"]]
                start=w["loop_start"]
                first=" → ".join(ops[:start]) or "初态"
                cycle=" → ".join(ops[start:])
                msg="全程可避开目标。" if w["misses_goal"] else "该循环只反驳全流程必停。"
                out.append("- "+r["profile"]["objectives"][k]["text"]+
                           f"按策略最多 {g['strategy']['upper']} 步。{first} 后可反复执行 {cycle}。"+msg)
                continue
            mark="有等长执行" if u["tight"] else "尚未证明最紧"
            out+=["- "+r["profile"]["objectives"][k]["text"]+
                  f"按给出的策略最多 {g['strategy']['upper']} 步，任意获准执行最多 {u['upper']} 步（{mark}）。"]
        if "diagnostic" in r:
            a=r["diagnostic"]
            out+=["","## 附加查询（不作为冻结前提）","",
                  ("最短 "+str(a["witness"]["length"])+" 步可达。" if a["possible"] else "不可达。")+
                  ("每条最大执行都会达到。" if a["inevitable_from_initial"] else "并非每条最大执行都会达到。")]
        out+=["","## 证明范围","",f"精确可达状态 {c['states']:,} 个，覆盖 {c['requests']:,} 个请求组合。"
              "只接受该闭包内的输入。原始字段的任意拼接可能不合法。","",
              "闭包在 product.closure，策略、下降秩与执行见证在 product.games。仅保证已列目标，收尾本身不保证计数正确。"]
        if r["blockers"]:out+=["","## 阻断项",""]+["- "+q for q in r["blockers"]]
    out+=["",f"Z3 {r['z3']}　{r['stats']['calls']} 次查询，分析耗时 {r['stats']['elapsed_ms']} 毫秒。"]
    return "\n".join(out)+"\n"


def document(r):
    body=render(r)
    report=axioms.render(r)
    if not r["complete"]:
        return body+"\n"+report
    title,rest=body.split("\n",1)
    if r["backend"]=="matrix":
        head,sep,tail=rest.partition("## 规模和可达性")
        if sep:return title+"\n"+head+report+"\n"+sep+tail
    return body+"\n"+report


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model",type=Path)
    for key in ("profile","query","prior","axioms"):
        ap.add_argument("--"+key,type=Path)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--budget",type=int,default=2_000_000)
    ap.add_argument("--ms",type=int,default=30000)
    ap.add_argument("--freeze",action="store_true")
    ap.add_argument("--require-stop",action="store_true",help="额外要求全部获准执行停止")
    args=ap.parse_args()
    core.require(not args.out.exists(),"输出目录已存在，另选空路径")
    core.require(args.ms>0 and args.budget>0,"预算必须是正整数")
    r=dict(format=6,backend="product" if args.profile else "matrix",z3=z.get_version_string(),
           inputs={},scopes=[],stability=None,blockers=[],complete=False,require_stop=args.require_stop)
    for name in ("model","profile","query","prior","axioms"):
        path=getattr(args,name)
        if path:r[name],r["inputs"][name]=load(path)
        else:r[name]=None
    budget=Budget(args.ms)
    try:
        solve(r,budget,args.budget)
    except Unproved as exc:
        r["blockers"].append(str(exc))
    r["blockers"].extend(r.get("audit",{}).get("issues",[]))
    r["stats"]=budget.stats()
    ok=r["complete"] and not r["blockers"]
    locked=ok and args.freeze
    r["result"]=("证明未决，不能冻结" if not r["complete"] else
                 "已冻结" if locked else "可供复核，尚未冻结" if ok else "有阻断项，未冻结")
    if r.get("inconsistent_start"):r["result"]="没有合法起点，已拦截"
    if locked:r["seal"]=core.digest(r)
    md=document(r)
    args.out.mkdir(exist_ok=False,parents=True)
    (args.out/"report.md").write_text(md,encoding="utf8")
    filename="model.lock.json" if locked else "analysis.json"
    (args.out/filename).write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print(r["result"],filename,r["stats"]["elapsed_ms"],"ms",*r["blockers"][:3])
    return 1 if r.get("inconsistent_start") else 3 if not r["complete"] else 0 if ok else 1


if __name__=="__main__":
    try:
        sys.exit(main())
    except (KeyError,TypeError,ValueError,OSError,IndexError,RecursionError,z.Z3Exception) as exc:
        print("输入或范围错误",exc,file=sys.stderr)
        sys.exit(2)
