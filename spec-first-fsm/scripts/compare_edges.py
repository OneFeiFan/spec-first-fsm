"""Compare separately gathered abstract implementation edges with a frozen specification."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def key(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def unique(pairs):
    require(len(pairs)==len(dict(pairs)), "JSON 键重复")
    return dict(pairs)


def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)


def text(x):
    return isinstance(x,str) and bool(x.strip())


def sequences(observed,results,s):
    """Check only user-supplied order. Gaps are evidence issues, not inferred project edges."""
    checks=[]
    used=set()
    starts={key(s["states"][i]) for i in s["initial"]}
    live={key(s["states"][i]) for i in s["reachable"]}
    declared=observed.get("traces",[])
    require(isinstance(declared,list),"traces 必须是数组")
    for item in declared:
        require(isinstance(item,dict) and set(item)=={"id","start","steps"} and
                text(item["id"]) and item["id"] not in used and item["start"] in ("initial","reachable"),
                "轨迹需要唯一 id、start 和 steps")
        used.add(item["id"])
        steps=item["steps"]
        require(isinstance(steps,list) and steps and all(type(i) is int and 1<=i<=len(results) for i in steps),
                "轨迹步骤应引用从 1 起的观察编号")
        rows=[results[i-1] for i in steps]
        gaps=[]
        if key(rows[0]["before"]) not in (starts if item["start"]=="initial" else live):
            gaps.append(dict(step=steps[0],reason="首个前态不符合声明的起点"))
        for left,right in zip(rows,rows[1:]):
            if key(left["after"])!=key(right["before"]):
                gaps.append(dict(step=right["observation"],previous=left["observation"],
                                 reason="前一步结果与下一步起点不一致"))
        failed=[v["observation"] for v in rows if v["status"]!="matches"]
        checks.append(dict(**item,gaps=gaps,nonmatching=failed,consistent=not gaps and not failed))
    return checks


def project_rows(lock,observed):
    """Expand only requested cells of the exact product. Never shrink the denominator."""
    c=lock["product"]["closure"]
    fields=lock["model"]["state"]
    ops=lock["model"]["operations"]
    parts=c["parts"]
    counter,token=c["counter"],c["token"]
    owners={op:(k,j) for k,p in parts.items() for j,op in enumerate(p["ops"])}
    require(set(ops)==set(owners) and c["requests"]==len(ops)*c["states"],"冻结操作覆盖不完整")
    def valid(s):
        if not isinstance(s,dict) or set(s)!=set(fields):return False
        if type(s[token]) is not bool or type(s[counter]) is not int:return False
        credits=spent=0
        for k,p in parts.items():
            if type(s[k]) is not str:return False
            node=c["types"][p["type"]]["nodes"].get(s[k])
            if node is None:return False
            credits+=node["credit"]
            spent+=node["spent"]
        return credits==s[counter] and spent==int(s[token]) and s[counter] in fields[counter]
    states=[]
    ids={}
    def register(s):
        if not valid(s):return None
        label=key(s)
        if label not in ids:
            ids[label]=len(states)
            states.append(s)
        return ids[label]
    require(register(c["initial"])==0,"初态不在冻结闭包内")
    matrix={}
    for obs in observed["observations"]:
        require(isinstance(obs,dict) and text(obs.get("op")),"观察操作缺失")
        src=register(obs.get("before"))
        register(obs.get("after"))
        op=obs["op"]
        if src is None or obs.get("context")!={} or op not in ops or (src,op) in matrix:continue
        s=states[src]
        k,j=owners[op]
        rows=c["types"][parts[k]["type"]]["rows"]
        hits=[e for e in rows if e["op"]==j and e["stage"]==s[k] and e["used"]==s[token]]
        require(len(hits)==1,"局部许可记录损坏")
        e=hits[0]
        dest=[]
        if e["decision"]=="allow":
            dst=register({**s,k:e["target"],token:e["next_used"],counter:s[counter]+e["delta"]})
            require(dst is not None,"后继离开冻结闭包")
            dest=[dst]
        matrix[src,op]=dict(src=src,op=op,context=0,decision=e["decision"],targets=dest,
                            rules=[ops[op][e["rule"]]["id"]])
    return dict(states=states,contexts=[{}],matrix=list(matrix.values()),initial=[0],reachable=list(range(len(states))))


def compare(lock, observed, source=None, review=None):
    require(isinstance(lock,dict) and type(lock.get("format")) is int and lock.get("format") in (1,2,3,5,6) and "seal" in lock, "需要已冻结的规范")
    body={k:v for k,v in lock.items() if k!="seal"}
    require(hashlib.sha256(key(body).encode()).hexdigest()==lock["seal"], "冻结内容与摘要不符")
    v5=lock["format"] in (5,6)
    if lock["format"]==6:
        require(lock["audit"]["complete"] and not lock["audit"]["issues"],"第六版公理审查未通过")
    compact=v5 and lock["backend"]=="product"
    if v5:
        require(lock["complete"] and lock["backend"] in ("matrix","product"),"第五版证明未完成")
        if compact:
            require(lock["domain"]=="exact_reachable" and not lock["product"]["issues"],"闭包无效")
        else:
            require(lock["domain"]=="all_legal" and all(s["certificate"]["complete"] for s in lock["scopes"]),"矩阵证明不完整")
    if lock["format"]==3 or (v5 and (lock["prior"] is not None or
                                     any(g["kind"] in ("deadline","projection","window") for g in lock["model"]["goals"].values()))):
        prior=lock.get("prior")
        require(isinstance(prior,dict) and "prior" in lock["modules"] and
                hashlib.sha256(key(prior["brief"]).encode()).hexdigest()==prior["seal"],
                "缺少有效先验记录")
    require(not lock["blockers"] and (compact or lock["scopes"][-1]["scope"]=="full"), "规范仍有阻断项")
    require(isinstance(observed,dict) and set(observed)-{"traces","evidence_sha256"}=={"seal","revision","observations"},
            "观察层需要 seal、revision、observations")
    require(observed["seal"]==lock["seal"],"观察记录对应另一份规范")
    require(text(observed["revision"]) and isinstance(observed["observations"],list),"缺实现版本或观察数组")
    fingerprint=observed.get("evidence_sha256")
    if source is not None or "evidence_sha256" in observed:
        require(source is not None and hashlib.sha256(source.read_bytes()).hexdigest()==fingerprint,
                "请用 --source 提供和观察摘要一致的原始证据")
    s=project_rows(lock,observed) if compact else lock["scopes"][-1]
    states={key(v):i for i,v in enumerate(s["states"])}
    contexts={key(v):i for i,v in enumerate(s["contexts"])}
    def index(row):
        return row["src"],row["context"],row["op"]
    table={index(row):row for row in s["matrix"]}
    results=[]
    passes=defaultdict(list)
    seen=set()
    for n,r in enumerate(observed["observations"],1):
        fields={"op","before","context","decision","after","evidence"}
        require(isinstance(r,dict) and set(r)==fields and text(r["evidence"]) and text(r["op"]),
                f"观察 {n} 需要明确操作、前后状态、上下文、结果与证据位置")
        require(r["decision"] in ("accept","reject"),f"观察 {n} 的 decision 无效")
        require(all(isinstance(r[k],dict) for k in ("before","context","after")),f"观察 {n} 的状态须为对象")
        src=states.get(key(r["before"]))
        dst=states.get(key(r["after"]))
        ctx=contexts.get(key(r["context"]))
        k=(src,ctx,r["op"])
        row=table.get(k)
        detail=dict(observation=n,**r)
        if row is None:
            status="unmapped"
            detail["gap_kind"]=("operation" if r["op"] not in lock["model"]["operations"] else
                                "source" if src is None else "context")
            reason={"operation":"模型未列此入口，核实业务边界后再决定是否扩充",
                    "source":"前态不在合法域中，回查前序写入和字段映射",
                    "context":"输入上下文未映射，核对身份和值域"}[detail["gap_kind"]]
        else:
            seen.add(k)
            detail.update(expected=row["decision"],rules=row["rules"],
                          allowed_targets=[s["states"][x] for x in row["targets"]],
                          source_reachable=src in s["reachable"])
            if r["decision"]=="reject" and key(r["before"])!=key(r["after"]):
                status,reason="reject_changed_state","报告拒绝仍改变了模型内的状态"
            elif r["decision"]=="reject" and row["decision"]=="allow":
                status,reason="required_blocked","规范要求允许，观察到拒绝"
            elif r["decision"]=="accept" and row["decision"]=="deny":
                status,reason="forbidden_accepted","禁止情形被接受，即使结果状态合法也违规"
            elif r["decision"]=="accept" and dst not in row["targets"]:
                if dst is not None:
                    status,reason="wrong_successor","目标单独合法，但不属于这一步的允许后继"
                else:
                    domains=lock["model"]["state"]
                    inside=(set(r["after"])==set(domains) and all(
                        key(r["after"][v]) in {key(a) for a in vals} for v,vals in domains.items()))
                    if inside:
                        status,reason="invalid_state","目标在原始值域内但不满足不变量"
                    else:
                        detail["gap_kind"]="target"
                        status,reason="unmapped","目标字段或取值超出抽象范围，需核实投影"
            else:
                status,reason="matches","仅这一条观察与规范吻合"
                passes[k].append(dst)
        detail.update(status=status,reason=reason)
        results.append(detail)
    # Missing evidence is not proof that code is missing. One permitted choice is sufficient.
    gaps=[row for k,row in table.items() if k not in seen]
    alternatives=[dict(**r,not_observed=sorted(set(r["targets"])-set(passes[k])))
                  for k,r in table.items() if k in passes and r["decision"]=="allow"
                  and set(r["targets"])-set(passes[k])]
    mismatches=[x for x in results if x["status"] not in ("matches","unmapped")]
    unknown=[x for x in results if x["status"]=="unmapped"]
    paths=sequences(observed,results,s)
    outside=[v["observation"] for v in results if v.get("source_reachable") is False]
    proof_gaps=[]
    if review is not None:
        require(isinstance(review,dict) and set(review)=={"seal","notes","questions"} and
                review["seal"]==lock["seal"] and text(review["notes"]) and
                isinstance(review["questions"],list) and all(map(text,review["questions"])),
                "独立复核必须对应这份快照，列明判断和剩余疑问")
        if review["questions"]:
            proof_gaps.append("独立复核仍有待定项，以下差异限于这份候选解释")
    supported=set()
    for path in paths:
        path["first_difference"]=None
        if path["start"]!="initial":
            continue
        prev=None
        for n in path["steps"]:
            row=results[n-1]
            if prev is None:
                if key(row["before"]) not in {key(s["states"][i]) for i in s["initial"]}:
                    path["first_difference"]=n
                    break
            elif key(prev["after"])!=key(row["before"]):
                path["first_difference"]=n
                break
            supported.add(n)
            if row["status"]!="matches":
                path["first_difference"]=n
                break
            prev=row
    for row in results:
        row["initial_trace_support"]=row["observation"] in supported
    total=len(table)
    missing=Counter(r["op"] for r in gaps)
    if compact:
        c=lock["product"]["closure"]
        total=c["requests"]
        missing=Counter({op:c["states"] for op in lock["model"]["operations"]})
        missing.subtract(op for _,_,op in seen)
        proof_gaps.append("按需展开精确可达域。单步证据无法覆盖全部调度、策略与终止义务")
    elif v5 and lock.get("require_stop"):
        proof_gaps.append("整体停止性仍需核实实现的动作边界和等待语义")
    if lock["format"] in (3,5,6) and not fingerprint:
        proof_gaps.append("尚未绑定静态证据文件的摘要")
    for k,g in lock["model"]["goals"].items():
        if g["kind"] in ("deadline","window","projection","progress","serial"):
            proof_gaps.append(k+" · "+g["kind"]+" 仍需独立核实策略、身份、并发或耗时假设，单步记录不足")
    coverage=None
    if not compact:
        live=set(s["reachable"])
        required={k for k in table if k[0] in live}
        linked={(states[key(x["before"])],contexts[key(x["context"])],x["op"])
                for x in results if x["initial_trace_support"] and x["status"]=="matches"}
        coverage=dict(total=len(required),observed=len(seen & required),
                      linked_matches=len(linked & required),missing_from_initial=sorted(required-linked),
                      outside_unobserved=len(set(table)-seen-required))
    return dict(seal=lock["seal"],revision=observed["revision"],observations=results,reachable_coverage=coverage,
                evidence_sha256=fingerprint,proof_gaps=proof_gaps,independent_review=review,
                conflicts_without_prefix=[v["observation"] for v in mismatches if not v["initial_trace_support"]],
                mapping_gaps=[dict(observation=x["observation"],kind=x["gap_kind"],op=x["op"]) for x in unknown],
                missing_by_op=dict(+missing),sparse=compact,unobserved_count=total-len(seen),
                traces=paths,trace_gaps=sum(len(x["gaps"]) for x in paths),unreachable_sources=outside,
                historical_format=lock["format"]==1,
                observed_combinations=len(seen),total_combinations=total,
                conflicts=len(mismatches),unmapped=len(unknown),by_kind=dict(Counter(v["status"] for v in results)),
                unobserved=gaps,unseen_permitted_alternatives=alternatives)


def render(d):
    out=["# 实现与冻结规范的双向核对","",d["revision"],"",
         f"实现到规范　{len(d['observations'])} 条观察中有 {d['conflicts']} 条冲突，"
         f"{d['unmapped']} 条无法映射。","",
         f"规范到实现　{d['observed_combinations']} / {d['total_combinations']} 个源状态、上下文和操作组合有观察。"
         f"其余 {d['unobserved_count']} 个缺证据。","","## 已定位的差异",""]
    if d.get("reachable_coverage"):
        a=d["reachable_coverage"]
        out[-2:-2]=[f"其中从初态连续执行且吻合的可达组合有 {a['linked_matches']} / {a['total']} 个。另有 {a['outside_unobserved']} 个不可达组合缺观察。完整域的缺口仍保留。",""]
    if d["independent_review"] and d["independent_review"]["questions"]:
        out[2:2]=["**仅冻结候选解释。独立复核仍有业务问题待确认，不能据此宣布验收通过。**",""]
    if d["evidence_sha256"]:
        out.append("已校验静态证据文件的摘要　"+d["evidence_sha256"][:12]+"。")
    if d["missing_by_op"]:
        if len(d["missing_by_op"])<=10:
            out.append("缺证据的组合按操作分布　"+"，".join(k+" "+str(v) for k,v in d["missing_by_op"].items())+"。")
        else:
            out.append(f"共 {len(d['missing_by_op'])} 个操作尚有缺口。逐操作计数见 comparison.json 的 missing_by_op。")
    for reason in d["proof_gaps"]:
        out.append("- "+reason+"。")
    if d["independent_review"]:
        out.append(d["independent_review"]["notes"])
        for note in d["independent_review"]["questions"]:
            out.append("- 待定　"+note)
    if d["conflicts_without_prefix"]:
        out.append("只有单步差异、没有从初态连续到达证据的观察　"+str(d["conflicts_without_prefix"])+"。")
    if d["historical_format"]:
        out.append("这份快照采用第一版格式，没有第二版的业务量词和进度核对。")
    if d["unreachable_sources"]:
        out.append("以下观察从模型不可达的状态出发，需要回查前序证据　"+str(d["unreachable_sources"]))
    for x in d["observations"]:
        if x["status"] in ("matches","unmapped"):
            continue
        out.extend([f"- 观察 {x['observation']} · {x['op']} · {x['evidence']}　{x['reason']}。",
                    f"  - 观察　`{key(x['before'])}`　`{key(x['context'])}`　→ {x['decision']}　`{key(x['after'])}`"])
        if "rules" in x:
            out.append("  - 依据　"+", ".join(x["rules"])+"　"+x["expected"]+"　允许成功后继 `"+key(x["allowed_targets"])+"`")
    if d["mapping_gaps"]:
        out+=["","## 模型边界与映射缺口",""]
        for item in d["mapping_gaps"]:
            x=d["observations"][item["observation"]-1]
            out.append(f"- 观察 {item['observation']} · {x['op']} · {x['evidence']}　{x['reason']}。")
    if d["traces"]:
        out+=["","## 顺序证据",""]
        for path in d["traces"]:
            out.append(f"- {path['id']}　"+("各步与衔接均吻合" if path["consistent"] else "需要回查"))
            if path["first_difference"] is not None:
                out.append(f"  - 从初态开始首个差异或边界缺口在观察 {path['first_difference']}。")
            for gap in path["gaps"]:
                out.append(f"  - 观察 {gap['step']}　{gap['reason']}")
            if path["nonmatching"]:
                out.append("  - 未吻合的观察　"+str(path["nonmatching"]))
    out+=["","缺证据不能直接判为漏实现。未观察到的可选后继单列，观察吻合也不代表其他路径已经覆盖。"]
    return "\n".join(out)+"\n"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("lock",type=Path)
    p.add_argument("observed",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--source",type=Path,help="仅校验观察所绑定的静态证据摘要")
    p.add_argument("--review",type=Path,help="冻结后发现的业务歧义，独立保存")
    a=p.parse_args()
    d=compare(load(a.lock),load(a.observed),a.source,load(a.review) if a.review else None)
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/"comparison.json").write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (a.out/"comparison.md").write_text(render(d),encoding="utf-8")
    print("conflicts",d["conflicts"],"unmapped",d["unmapped"],"without evidence",d["unobserved_count"])
    if d["conflicts"]: return 1
    return 3 if d["proof_gaps"] or d["unmapped"] or d["unobserved_count"] or d["trace_gaps"] or d["unreachable_sources"] else 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (KeyError,ValueError,TypeError,OSError,RecursionError,IndexError) as err:
        print("输入错误",err,file=sys.stderr)
        sys.exit(2)
