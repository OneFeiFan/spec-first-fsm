"""Ask one concrete question at a time. Never turn a solver witness into a decision."""
import argparse
import hashlib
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
from reply_binding import answers,project_scope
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


def protect(b,a,r,bundle,space,budget):
    """Preserve both user pauses and answer imports before showing any choices."""
    if r["status"] in ("conflict","unknown"):return
    imported=set()
    reserved=set()
    if bundle:
        review=bundle["review"]
        for claim in review["claims"]:
            if claim["id"] not in review["active"]:continue
            if claim["kind"]=="defer":imported.add(claim["topic"])
            if claim["kind"] in ("scope","outside","stated"):
                reserved.add(claim["topic"])
    holds=set(a["deferred"])|imported
    current={q["id"] for q in r["questions"]}
    for name in ("held_outside","protected","imported_holds","reserved_topics"):
        r.pop(name,None)
    if imported:r["imported_holds"]=sorted(imported)
    if reserved&current:r["reserved_topics"]=sorted(reserved&current)
    r["deferred"]=sorted(holds&current)
    if holds-current:
        r["held_outside"]=sorted(holds-current)
    elif holds and current-holds:
        try:
            if space is None:space=Space(b,a,budget)
            r["protected"]=space.screen_pauses(holds,r["questions"])
        except Unproved as e:
            r["protected"]=dict(holds=sorted(holds),unknown=str(e))


def available(r):
    guard=r.get("protected",{})
    if r.get("held_outside") or guard.get("unknown"):return set()
    if r.get("deferred") and (guard.get("holds")!=sorted(r["deferred"]) or not guard.get("count")):
        return set()
    return ({q["id"] for q in r.get("questions",[])}-set(r.get("deferred",[]))
            -set(guard.get("blocked",{}))-set(r.get("reserved_topics",[])))


def update(prev,args):
    log=list(prev["history"])
    check(prev["result"]["status"]!="unknown","求解未决，请调整预算后重试")
    check(core.label(args.quote),"须保留确认或修改的原话")
    q=prev["result"]
    if prev.get("answers",{}).get("deferred") and not args.undo:
        pending=set(prev["answers"]["deferred"])
        check(pending<=set(q.get("deferred",[])) and not q.get("held_outside") and
              (len(q["questions"])==len(q["deferred"]) or "protected" in q),
              "旧版暂缓缺少联合检查或对应场景，请用 --revision-of 逐项保留后重审")
    allowed=available(q)
    visible={w["id"]:w for w in q.get("questions",[]) if w["id"] in allowed}
    if args.choose or args.once:
        text=args.quote
        check(not tentative_quote(text,text),
              "答复仍有疑问或未定措辞，保留原话，不据此选择、增加约束或撤销")
    if args.approve:
        check(not q.get("held_outside") and not q.get("deferred"),"仍有暂缓，不能确认")
        if args.scope=="project":
            project_scope(prev,args.quote)
        check(q["status"]=="review" and not q["stale_picks"],"仍有未决或失效回答，不能确认")
        check(args.approve==prev["review_hash"],"请使用用户审阅的同一份 review.md 摘要")
        log.append(dict(op="approve",id="review",quote=args.quote,hash=args.approve,scope=args.scope or "demo"))
    elif args.choose:
        key,sep,k=args.choose.partition("=")
        check(key in allowed,"该项已定、暂缓或可能影响保留的决定，不能直接选择")
        check(sep and key in visible and k in visible[key]["options"],"选项不在可行回答中。意图超出范围时用 --other")
        log.append(dict(op="picks",id=key,choice=k,quote=args.quote))
    elif args.once:
        check(not (q.get("deferred") or q.get("held_outside") or q.get("reserved_topics")),
              "限次可能影响已保留的决定，先核对原话和暂缓范围")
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
    answers(log)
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
    if r.get("held_outside"):
        return ["# 先核对暂缓范围","","原问题已改名、消失或不在共同路径上。请核对原话，勿换个说法追问。"]
    if r.get("protected",{}).get("unknown"):
        return ["# 暂缓的影响还没算清","","保留原回答，本次暂停。"+r["protected"]["unknown"]]
    allowed=available(r)
    q=next((q for q in r["questions"] if q["id"] in allowed),None)
    if not q and r.get("reserved_topics"):
        return ["# 先核对原话和暂缓范围","","该事项已有明确陈述或范围限制。请把原话与模型对应，勿重复发问。"]
    if not q and r.get("protected",{}).get("blocked"):
        return ["# 暂时保留","","其余问题的某个答复会排除暂缓事项的可行做法。暂停提问，保留原有选择。"]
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
            if row.get("from_round"):
                label="从上一版保留的暂缓　"+row["id"]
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
    if r.get("imported_holds"):lines+=["原话中已暂缓　"+"、".join(r["imported_holds"]),""]
    if r.get("reserved_topics"):lines+=["已有明确陈述或范围声明，不再追问　"+"、".join(r["reserved_topics"]),""]
    guard=r.get("protected",{})
    if guard.get("unknown"):lines+=["未确认其他答复能保留暂缓事项，暂停。"+guard["unknown"],""]
    for item,v in guard.get("blocked",{}).items():
        example="、".join(k+" → "+code for k,code in v["lost"].items())
        lines+=["暂停询问 "+item+"。若选 "+v["answer"]+"，将排除暂缓组合「"+example+"」。",""]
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
        tail="。暂不追加限制。" if r.get("deferred") or r.get("held_outside") or r.get("reserved_topics") else "。是否必须限制为一次？"
        lines+=["- 同一笔可能重复出现「"+b["effects"][w["effect"]]+"」。"+tell(b,w["steps"])+tail]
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
    p.add_argument("--via-review",action="append",type=Path,default=[],help="按先后给出两版之间的原话审阅记录，可重复")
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
    check(not args.via_review or (args.replies and args.revision_of),"中间原话审查只用于关联旧版的答复修订")
    check(not (args.prev and args.replies),'接续时不能更换答复依据，请另开修订')
    modules={f:sha(HERE/f) for f in ("discover.py","synthesis.py","spec_only.py","proof_base.py")}
    legacy=dict(modules,**{"synthesis.py":"9cb7d8427888adfae8312e8bc582a10bd4556927f5ed7469f22dda79a98e3ae5"})
    modules["reply_review.py"]=sha(HERE/"reply_review.py")
    modules["reply_binding.py"]=sha(HERE/"reply_binding.py")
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
            allowed=(modules,)
        reply_binding.previous_pauses(old)
        check(answers(old["history"])==old["answers"],"历史与当前答复不一致")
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
    if "derivation" in b:
        import stage_bridge
        modules.update({k+".py":sha(HERE/(k+".py")) for k in stage_bridge.MODULES})
        allowed=(modules,)
        if args.approve:
            stage_bridge.verify(b,args.scope or "demo",old)
    if args.prev:
        check(old["modules"] in allowed and old["z3"]==z.get_version_string(),"求解环境已变，需要新版本复核")
    if args.revision_of:
        previous=verify(args.revision_of)
        reply_binding.previous_pauses(previous)
        check(answers(previous["history"])==previous["answers"],"旧版历史与答复不一致")
        for key,row in previous["answers"]["deferred"].items():
            history.append(dict(op="deferred",id=key,quote=row["quote"],from_round=previous["seal"]))
        check(not previous.get("reply_bundle") or args.replies,"修订不能丢掉旧的答复及关联规则")
        earlier=read(args.revision_of/"brief.json")
        if 'derivation' in earlier:
            check('derivation' in b and earlier['derivation']['source']['kind']==b['derivation']['source']['kind'],
                  '修订不能丢掉生效记录或更换教学与项目范围')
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
              previous.get("reply_bundle") if args.revision_of else None,via=[read(p) for p in args.via_review])
        if lineage:
            check(set(lineage["quotes"])<={v["reply"] for v in bundle["review"]["data"]["turns"]},
                  "原话记录缺少前版尚未覆盖的自由回复")
    if 'derivation' in b and b['derivation']['source']['kind']=='project':
        check(bundle and bundle['review']==b['derivation']['source']['review'],'请同时提供对应的原话审查和映射')
    a=answers(history)
    t=Budget(args.ms)
    space=None
    if args.prev and a["picks"]==old["answers"]["picks"] and a["once"]==old["answers"]["once"]:
        r=old["result"]
        if r["status"]!="conflict":
            r["deferred"]=sorted(set(a["deferred"])&{q["id"] for q in r["questions"]})
            r["status"]=("approved" if args.approve else "revise" if a["other"]
                         else "ask" if r["questions"] else "review")
    else:
        try:
            space=Space(b,a,t)
            r=space.solve()
            t.left()
        except Unproved as e:
            r=dict(status="unknown",reason=str(e))
    protect(b,a,r,bundle,space,t)
    if args.focus:
        check(r["status"]=="ask" and args.focus in available(r),"聚焦的问题必须可达、未定且保留所有暂缓组合")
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
    return 3 if r.get("protected",{}).get("unknown") else {"conflict":1,"unknown":3}.get(r["status"],0)


if __name__=="__main__":
    try:sys.exit(main())
    except (ValueError,KeyError,TypeError,IndexError,RecursionError,OSError,z.Z3Exception) as e:
        print("输入或记录错误",e,file=sys.stderr)
        sys.exit(2)
