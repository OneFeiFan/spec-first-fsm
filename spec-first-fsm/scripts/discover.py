"""Ask one concrete question at a time. Never turn a solver witness into a decision."""
import argparse
import hashlib
import re
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
if __name__=="__main__" and importlib.util.find_spec("z3") is None:
    py=Path.home()/".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if not py.exists() or py.resolve()==Path(sys.executable).resolve():
        sys.exit("需要已安装 z3-solver 的 Python")
    sys.exit(subprocess.call([str(py),"-I","-B","-X","utf8",str(Path(__file__).resolve()),*sys.argv[1:]]))
sys.path.insert(0,str(HERE))
import z3 as z
import spec_only as core
import reply_binding
from reply_review import tentative_quote
from spec_only import require as check
from proof_base import Budget,Unproved
from synthesis import Space,check_brief,obligations,target,effects,DENY


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=core.unique)


def save(p,obj):
    with p.open("x",encoding="utf8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(p):
    r=read(p/"round.json")
    check(r["seal"]==core.digest({k:v for k,v in r.items() if k!="seal"}),"问答记录摘要不符")
    check(sha(p/"brief.json")==r["brief_hash"],"原始需求已变化，另开版本，不沿用旧回答")
    check(sha(p/"review.md")==r["review_hash"],"待审材料已变化，不能据旧记录确认")
    return r


def answers(history):
    result=dict(picks={},once={},deferred={},other={})
    for row in history:
        op,key=row["op"],row["id"]
        slot="once" if key.startswith("once:") else "picks"
        if op=="undo":
            for d in result.values():d.pop(key,None)
            continue
        if op=="approve":continue
        check(key not in result[slot],"已确认的问题须先撤销再改答")
        check(key not in result["other"],"有选项以外的原话，请修订模型或先明确撤回旧意见")
        result["deferred"].pop(key,None)
        result["other"].pop(key,None)
        result[op][key]=dict(choice=row.get("choice"),quote=row["quote"])
    result["once"]={k[5:]:v for k,v in result["once"].items()}
    return result


def project_scope(record,quote):
    """Check active answers even when importing a previously recorded approval."""
    check(core.label(quote) and not tentative_quote(quote,quote),
          "原话含疑问、犹豫、转述或暂缓，不能确认项目范围")
    if (record.get('revision') or {}).get('quotes'):
        check(record.get('reply_bundle'),"候选之外的答复尚未逐条对应模型")
    check(not re.search(r'没[有想定]|先[不别]|不要|不[能确认通过同批接采冻结]|等等|暂[缓停不]|撤[回销]|[?？]|演练|示例|仅供',quote)
          and not re.search(r'(?:未|没|拒绝|并非|不是|无法|不能算|不代表|尚未|不予|有待|再|请|待)(?:正式|最终|我|你|他|她|我们|对方|被|予以|作出|给出|\s){0,3}(?:同意|采纳|确认|批准|通过|接受|认可|冻结)',quote)
          and re.search(r'同意|采纳|确认|按这|批准|通过|就这样|可以冻结|确认冻结|接受|认可',quote),
          "没有清楚的项目采纳原话，请先保留待审")
    active=answers(record['history'])
    check(not active['deferred'] and not active['other'],'仍有暂缓或候选以外的意见，请明确处理去向')
    for kind in ('picks','once'):
        for row in active[kind].values():
            text=row['quote']
            check(core.label(text) and not tentative_quote(text,text),'旧选择仍有疑问或未定措辞，请先复核')


def update(prev,args):
    log=list(prev["history"])
    check(prev["result"]["status"]!="unknown","求解未决，请调整预算后重试")
    check(core.label(args.quote),"须保留确认或修改的原话")
    q=prev["result"]
    visible={w["id"]:w for w in q.get("questions",[])}
    if args.choose or args.once or args.undo:
        text=re.sub(r'撤[回销]暂缓','撤回决定',args.quote) if args.undo else args.quote
        check(not tentative_quote(text,text),
              "答复仍有疑问或未定措辞，保留原话，不据此选择、增加约束或撤销")
    if args.approve:
        if args.scope=="project":
            project_scope(prev,args.quote)
        check(q["status"]=="review" and not q["stale_picks"],"仍有未决或失效回答，不能确认")
        check(args.approve==prev["review_hash"],"请使用用户审阅的同一份 review.md 摘要")
        log.append(dict(op="approve",id="review",quote=args.quote,hash=args.approve,scope=args.scope or "demo"))
    elif args.choose:
        key,sep,k=args.choose.partition("=")
        check(sep and key in visible and k in visible[key]["options"],"选项不在可行回答中。意图超出范围时用 --other")
        log.append(dict(op="picks",id=key,choice=k,quote=args.quote))
    elif args.once:
        check(args.once in {x["effect"] for x in q.get("repeats",[])},"这轮没有该项重复效果的反例")
        log.append(dict(op="once",id="once:"+args.once,quote=args.quote))
    elif args.undo:
        a=prev["answers"]
        key=args.undo
        check(any(key in a[n] for n in ("picks","other","deferred")) or
              (key.startswith("once:") and key[5:] in a["once"]),"没有该项可撤销的回答")
        log.append(dict(op="undo",id=key,quote=args.quote))
    else:
        key=args.other or args.defer
        check(key in visible,"只能对本轮有依据的问题保留意见")
        log.append(dict(op="other" if args.other else "deferred",id=key,quote=args.quote))
    return log


def tell(b,steps):
    words=[]
    for s,e,k in steps:
        event=b["events"][e]
        words.append(event["action"]+"（"+event["outcomes"][k]["text"]+"）")
    return " → ".join(words) or b["states"][b["initial"]]


def question(b,q,r):
    event=b["events"][q["event"]]
    seq=" → ".join(b["events"][e]["action"] for _,e,_ in q["prefix"])
    lines=["# 先定一件事",""]
    if seq:lines += ["已经发生　"+seq+"。",""]
    lines+=[b["states"][q["at"]]+"。"+event["question"],""]
    for i,k in enumerate(q["options"],1):
        lines.append(f"{i}. "+event["outcomes"][k]["text"])
    warnings=[]
    for sample in r["repeats"]:
        for s,e,k in sample["steps"]:
            if s+"."+e==q["id"]:
                warnings.append("有一种处理顺序会让同一笔重复出现「"+b["effects"][sample["effect"]]+"」。")
    for sample in r["lost_goals"]:
        for s,e,k in sample["steps"]:
            if s+"."+e==q["id"]:
                warnings.append("选「"+event["outcomes"][k]["text"]+"」后，存在一种走法让本单再也无法到达「"+b["states"][sample["goal"]]+"」。")
    if warnings:lines+=["",warnings[0]]
    lines+=["","也可以直接说其他做法，或暂时不决定。"]
    return lines


def next_page(b,r):
    status=r["status"]
    if status=="conflict":return ["# 有要求无法同时满足","","请先看审阅页里互相冲突的原话。暂不选方案。"]
    if status=="unknown":return ["# 尚未算完","",r["reason"],"","保留为未决，不能用来指导开发。"]
    if status=="revise":return ["# 需要补一种做法","","保留了你的原话。先修改候选范围，再用新版本推演。"]
    if status=="approved":return ["# 已确认本次范围","","确认记录已保存。接下来对这份规则进行独立审查，审查通过后才能冻结。"]
    if r["stale_picks"]:return ["# 先处理失效的回答","","前面的选择改变了路径。请核对并撤销已失去原场景的回答。"]
    if status=="review" and r.get("held_outside"):
        return ["# 保留先前的暂缓","","原来的情形已不在当前可问范围。先核对为何消失，不能直接按项目采纳。"]
    if status=="review":return ["# 请核对整份规则","","所有可达操作都已确定。请查看 review.md 中的范围、提议、结果与风险，确认是否采用，或指出遗漏。"]
    q=next((q for q in r["questions"] if q["id"] not in r["deferred"]),None)
    return question(b,q,r) if q else ["# 暂时保留","","尚有你选择稍后决定的问题。不会自动替你选择。"]


def review(b,r,a,history,bundle=None):
    status=r["status"]
    lines=["# "+b["name"]+" · "+b["version"],"","## 已有原话与待确认的范围",""]
    for k,item in b["sources"].items():
        lines.append("- "+k+"　"+reply_binding.source_label(bundle,k,item)+"　"+item["text"].replace("\n","\n  "))
    lines+=["","范围内　"+b["inside"],"","范围外　"+b["outside"],""]
    if history:
        lines+=["## 决策经过",""]
        for row in history:
            if row["op"]=="approve":continue
            label={"picks":"选择","once":"只允许一次","undo":"撤销","other":"需要补充","deferred":"暂缓"}[row["op"]]
            lines.append("- "+label+"　"+row["quote"])
        lines.append("")
    if status=="unknown":return lines+["未决　"+r["reason"]]
    if status=="conflict":
        lines+=["## 一组不能同时满足的条件",""]
        for row in r["conflict"]:
            text=b["sources"][row["source"]]["text"] if row.get("source") in b["sources"] else row.get("quote","本轮确认")
            lines.append("- "+text+"　`"+core.canonical(row)+"`")
        return lines+["","只说明在本次候选范围内没有解。请核对范围是否漏掉了做法。"]
    if r["questions"]:
        lines+=["## 还需决定","",f"当前有 {len(r['questions'])} 处会给出不同结果。请先看 next.md 的一个场景。后续问题随回答更新。",""]
    if r["stale_picks"]:lines+=["需核对失效回答　"+"、".join(r["stale_picks"]),""]
    if r.get("held_outside"):lines+=["已暂缓但不再可问　"+"、".join(r["held_outside"]),""]
    if status=="revise":lines+=["现有选项没有表达所需做法，请另开版本，不得沿用为批准。",""]
    lines+=["## 从现有条件可以推出什么",""]
    if any(x["kind"]=="proposal" for x in b["sources"].values()):
        lines+=["这里只是在试算提议。若提议与原话不符，应修订提议后重新比较。",""]
    for row in obligations(b,a):
        k=row["value"]
        lines.append("- "+({"once":"同一笔至多一次　","reach":"必须存在一条路径到达　","avoid":"不可到达　"}[row["kind"]])+
                     (b["effects"][k] if row["kind"]=="once" else b["states"][k]))
    lines+=["","以下结论取决于列出的阶段、动作、候选结果和已保留的要求。",""]
    for key,code in r["fixed"].items():
        s,e=key.split(".")
        event=b["events"][e]
        why="本轮选择" if key in a["picks"] else "条件推导"
        for fact in b["rules"]:
            if fact["at"]==s and fact["on"]==e:
                why=("待确认提议" if b["sources"][fact["source"]]["kind"]=="proposal" else "给定规则")+" "+fact["source"]
        dest=target(b,s,e,code)
        emitted=effects(b,e,code)
        text=event["outcomes"][code]["text"]
        lines.append("- "+b["states"][s]+"，遇到「"+event["action"]+"」　"+text+" → "+b["states"][dest]+
                     ("。记入 "+"、".join(b["effects"][x] for x in emitted) if emitted else "")+"（"+why+"）")
    if r["impossible_states"]:
        lines+=["","当前没有路径到达　"+"、".join(b["states"][k] for k in r["impossible_states"])]
    if r.get("different_path"):
        lines+=["","每种方案都有路到达，具体步骤随选择而变　"+"、".join(b["states"][k] for k in r["different_path"])]
    if r["conditional_states"]:
        lines+=["","取决于前面选择的阶段　"+"、".join(b["states"][k] for k in r["conditional_states"])]
    lines+=["","## 组合后才看得到的情况","",
            "每条路径都能在至少一种保留下来的做法中发生。不同例子可能采用不同做法。先核实环境是否允许这种顺序。",""]
    for w in r["repeats"]:
        lines+=["- 同一笔可能重复出现「"+b["effects"][w["effect"]]+"」。"+tell(b,w["steps"])+"。是否必须限制为一次？"]
    for w in r.get("lost_goals",[])[:3]:
        lines+=["- "+tell(b,w["steps"])+"。在这套规则下，本单此后不再能到达「"+b["states"][w["goal"]]+"」。请核对是否有意结束。"]
    for w in r["order_changes"][:3]:
        lines+=["- 同一起点　"+tell(b,w["prefix"]),"  - 先后顺序一　"+tell(b,w["first"]),
                "  - 先后顺序二　"+tell(b,w["second"])]
    if len(r["order_changes"])>3:lines+=["","其余先后顺序见 round.json。"]
    if not r["repeats"] and not r["order_changes"]:lines+=["本范围内没有找到重复效果或两种起初可办的动作交换后产生差异的例子。"]
    lines+=["","## 签字前再核对","",
            "每笔从「"+b["states"][b["initial"]]+"」开始。同一阶段收到同一事件，总按同一规则处理。各动作按顺序原子完成。",
            "从起点无法进入的阶段不作为业务入口。若收到这样的外部输入，提议在边界拒绝并核对数据来源。",
            "请检查有没有漏掉身份、重启、时间或同时写入。确认只覆盖这份材料中的行为和范围。"]
    return lines


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("brief",type=Path,nargs="?")
    p.add_argument("--prev",type=Path)
    p.add_argument("--revision-of",type=Path,help="新版本关联前一版及其未覆盖的回答，不继承批准")
    p.add_argument("--replies",type=Path,help="已审阅的 reply_review 记录")
    p.add_argument("--bindings",type=Path,help="与声明一一核对的来源、行为和证明目标")
    p.add_argument("--carry",type=Path,help="需要保留自由意见的 policy_dialogue 会话")
    p.add_argument("--focus",help="优先展示与用户最新补充直接相关的可行问题")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--ms",type=int,default=20000)
    g=p.add_mutually_exclusive_group()
    for name in ("choose","defer","once","undo","other","approve"):
        g.add_argument("--"+name)
    p.add_argument("--quote")
    p.add_argument("--scope",choices=("demo","project"),help="确认的实际范围。仅真实项目已明确采纳时用 project")
    args=p.parse_args()
    check(not args.scope or args.approve,"只有明确采纳时才选择确认范围")
    check(args.ms>0 and not args.out.exists(),"请使用正数预算和新目录")
    check(bool(args.replies)==bool(args.bindings) and (not args.carry or args.replies),'答复与映射须同时提供')
    check(not (args.prev and args.replies),'接续时不能更换答复依据，请另开修订')
    modules={f:sha(HERE/f) for f in ("discover.py","synthesis.py","spec_only.py","proof_base.py")}
    legacy=dict(modules)
    modules["reply_review.py"]=sha(HERE/"reply_review.py")
    lineage=None
    bundle=None
    if args.prev:
        check(not args.brief and not args.revision_of,"上轮记录已包含原始需求。变更需求请另开版本")
        old=verify(args.prev)
        # V8 has the same answer semantics. Its approvals have no project scope tag.
        v8=dict(legacy,**{"discover.py":"5882e45ad69ab89c3da3b72248baada52c0e20163e71ae8e059be149393fbd8e"})
        v10=dict(legacy,**{"discover.py":"05148d1f20c87113760b7be2481f83183d3429f7902734172afde25f9a527777"})
        v12=dict(legacy,**{"discover.py":"64213995619424b965f80ac2287abcb38dc690e331f8630414f8cd7bec87d992"})
        bundle=old.get("reply_bundle")
        allowed=(modules,v8,v10,v12)
        if bundle:
            modules.update({f:sha(HERE/f) for f in ("reply_review.py","reply_binding.py")})
            allowed=(modules,)
        check(old["modules"] in allowed and old["z3"]==z.get_version_string(),"求解环境已变，需要新版本复核")
        lineage=old.get("revision")
        source=args.prev/"brief.json"
        history=update(old,args)
    else:
        check(args.brief and not any((args.choose,args.other,args.defer,args.once,args.undo,args.approve,args.quote)),
              "首轮只提供 brief 文件。回答时指定 --prev 目录")
        source=args.brief
        history=[]
    b=read(source)
    check_brief(b)
    if args.revision_of:
        previous=verify(args.revision_of)
        check(not previous.get("reply_bundle") or args.replies,"修订不能丢掉旧的答复及关联规则")
        earlier=read(args.revision_of/"brief.json")
        check(earlier["version"]!=b["version"],"修订必须使用新版本号")
        additions=list(dict.fromkeys([*(previous.get("revision") or {}).get("quotes",[]),
                    *(v["quote"] for v in previous["answers"]["other"].values())]))
        check(set(additions)<={v["text"] for v in b["sources"].values()},
              "请逐字保留未被旧选项覆盖的回答，再补充新的状态和动作")
        lineage=dict(previous=previous["seal"],version=earlier["version"],quotes=additions,
                     added_states=sorted(set(b["states"])-set(earlier["states"])),
                     added_events=sorted(set(b["events"])-set(earlier["events"])),
                     retired_events=sorted(set(earlier["events"])-set(b["events"])),
                     old_decisions_for_review=previous["history"])
    if args.replies:
        bundle=reply_binding.attach(b,read(args.replies),read(args.bindings),
              read(args.carry) if args.carry else None,
              previous.get("reply_bundle") if args.revision_of else None)
        if lineage:
            check(set(lineage["quotes"])<={v["reply"] for v in bundle["review"]["data"]["turns"]},
                  "原话记录缺少前版尚未覆盖的自由回复")
        modules.update({f:sha(HERE/f) for f in ("reply_review.py","reply_binding.py")})
    a=answers(history)
    t=Budget(args.ms)
    if args.prev and a["picks"]==old["answers"]["picks"] and a["once"]==old["answers"]["once"]:
        r=old["result"]
        if r["status"]!="conflict":
            r["deferred"]=sorted(set(a["deferred"])&{q["id"] for q in r["questions"]})
            r["status"]=("approved" if args.approve else "revise" if a["other"]
                         else "ask" if r["questions"] else "review")
    else:
        try:
            r=Space(b,a,t).solve()
            t.left()
        except Unproved as e:
            r=dict(status="unknown",reason=str(e))
    held_outside=sorted(set(a["deferred"])-{q["id"] for q in r.get("questions",[])})
    if held_outside:r["held_outside"]=held_outside
    else:r.pop("held_outside",None)
    if args.focus:
        check(r["status"]=="ask" and any(q["id"]==args.focus for q in r["questions"]) and
              args.focus not in r["deferred"],"聚焦的问题必须有可达分歧且没有被暂缓")
        r["questions"].sort(key=lambda q:q["id"]!=args.focus)
    bound=None
    extra=[]
    if bundle:
        bound=reply_binding.inspect(bundle,b,r.get("fixed",{}),obligations(b,a))
        extra=reply_binding.lines(bundle,bound)
        if args.approve:
            check(not bound["issues"] and bound==old.get("reply_check"),"答复仍未闭合或依据有变化，不能确认")
    folder=args.out
    folder.mkdir(parents=True,exist_ok=False)
    (folder/"brief.json").write_bytes(source.read_bytes())
    prompt=next_page(b,r)
    if bound and bound["issues"] and r["status"]=="review":
        prompt=["# 暂不能确认","",bound["issues"][0],"","请先核对审阅页中的原话与行为。"]
    (folder/"next.md").write_text("\n".join(prompt)+"\n",encoding="utf8")
    if args.approve:
        (folder/"review.md").write_bytes((args.prev/"review.md").read_bytes())
    else:
        (folder/"review.md").write_text("\n".join(review(b,r,a,history,bundle)+extra)+"\n",encoding="utf8")
    data=dict(format=7,brief_hash=sha(folder/"brief.json"),review_hash=sha(folder/"review.md"),
              previous=old["seal"] if args.prev else None,revision=lineage,history=history,answers=a,result=r,
              modules=modules,z3=z.get_version_string(),stats=t.stats())
    if bundle:data.update(reply_bundle=bundle,reply_check=bound)
    data["seal"]=core.digest(data)
    save(folder/"round.json",data)
    print(r["status"],len(r.get("questions",[])),"review",data["review_hash"])
    return {"conflict":1,"unknown":3}.get(r["status"],0)


if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,KeyError,TypeError,IndexError,RecursionError,OSError,z.Z3Exception) as e:
        print("输入或记录错误",e,file=sys.stderr)
        sys.exit(2)
