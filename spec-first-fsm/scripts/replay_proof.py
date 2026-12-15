"""Offline certificate and raw witness replay. Does not call Z3 or re-run search."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as check


def walk(m,compiled,initial,w,visit=None):
    """Replay through original rules, not the compressed table."""
    s=initial.copy()
    check(compiled[0](s),"证据未从初态出发")
    if visit:visit(s,0)
    for i,step in enumerate(w["steps"],1):
        candidates=[(r,post) for r,guard,post in compiled[2][step["op"]] if guard(s,{})]
        check(len(candidates)==1,"原规则未唯一覆盖执行步骤")
        r,post=candidates[0]
        check(r["id"]==step["rule"] and r["decision"]=="allow","步骤未获原规则授权")
        check(set(step["set"])<=set(r["writes"]),"步骤超出写集")
        t={**s,**step["set"]}
        for k,v in step["set"].items():
            check(type(v)==type(m["state"][k][0]) and v in m["state"][k],"结果越界")
        check(post(s,{},t),"步骤违反原始后置条件")
        if visit:visit(t,i)
        s=t
    check(len(w["steps"])==w["length"] and core.canonical(s)==core.canonical(w["end"]),"记录终点不符")
    return s


def compressed(r,compiled):
    m=r["model"]
    p=r["product"]
    c=p["closure"]
    initial=c["initial"]
    token=c["token"]
    parts=c["parts"]
    check(set(parts)==set(m["state"])-{token,c["counter"]},"局部字段不全")
    allops=[op for x in parts.values() for op in x["ops"]]
    check(len(allops)==len(set(allops)) and set(allops)==set(m["operations"]),"操作分配错误")
    paths=steps=0
    def replay(w,visit=None):
        nonlocal paths,steps
        paths+=1
        steps+=w["length"]
        return walk(m,compiled,initial,w,visit)
    free,spent=1,0
    for k,x in parts.items():
        t=c["types"][x["type"]]
        nodes=t["nodes"]
        check(set(nodes)==set(m["state"][k]),"缺少局部阶段")
        a=sum(n["spent"]==0 for n in nodes.values())
        free,spent=free*a,spent*a+free*(len(nodes)-a)
        rows={(e["op"],e["stage"],e["used"]):e for e in t["rows"]}
        check(len(rows)==len(t["rows"])==len(x["ops"])*len(nodes)*2,"局部请求不全")
        for phase,node in nodes.items():
            state=initial.copy()
            path=[]
            for j in node["path"]:
                e=rows[j,state[k],state[token]]
                op=x["ops"][j]
                state.update({k:e["target"],token:e["next_used"],c["counter"]:state[c["counter"]]+e["delta"]})
                path.append(dict(op=op,rule=m["operations"][op][e["rule"]]["id"],
                                 set={v:state[v] for v in m["operations"][op][e["rule"]]["writes"]}))
            check(state[k]==phase and int(state[token])==node["spent"] and state[c["counter"]]==node["credit"],
                  "反向构造路径不符合局部账目")
            replay(dict(steps=path,end=state,length=len(path)))
    check(free+spent==c["states"] and c["states"]*len(allops)==c["requests"],"覆盖数量不符")
    for k,g in p["goals"].items():
        if g["witness"]:
            state=replay(g["witness"])
            check(compiled[3][k][1](state),"业务目标见证不符")
        check(g["ok"]==((g["witness"] is None)==(g["kind"]=="avoid")),"目标判断与见证矛盾")
    for name,game in p["games"].items():
        accepted=r["profile"]["objectives"][name]["accept"]
        for mode in ("strategy","inevitable"):
            info=game[mode]
            if "loop" in info:
                w=info["loop"]
                check(mode=="inevitable" and info["upper"] is None and 0<=w["loop_start"]<w["length"]
                      and r["blockers"],"非法循环结论")
                snapshot=[]
                reached=[]
                def observe(s,i):
                    if i==w["loop_start"]:snapshot.append(s.copy())
                    if all(s[k] in accepted for k in parts):reached.append(i)
                check(replay(w,observe)==snapshot[0] and w["misses_goal"]==bool(not reached),"循环或目标记录不符")
                continue
            b=info["bonus"]
            ranks=info["ranks"]
            policy={(e["type"],e["stage"],e["used"]):e["op_index"] for e in info["policy"]}
            check(b>=0 and info["upper"]==b+sum(ranks[x["type"]][initial[k]] for k,x in parts.items()),
                  "全局初态秩不符")
            for kind,t in c["types"].items():
                for stage,node in t["nodes"].items():
                    here=ranks[kind][stage]
                    check(here>=int(stage not in accepted),"负秩或未完成状态秩为零")
                    for used in (False,True):
                        if int(used)!=node["spent"] and not (used and t["external"]):continue
                        es=[e for e in t["rows"] if e["stage"]==stage and e["used"]==used and e["decision"]=="allow"]
                        if mode=="strategy":
                            if stage in accepted:continue
                            es=[e for e in es if policy[kind,stage,used]==e["op"]]
                        check(es or stage in accepted,"未达目标的状态没有下一步")
                        for e in es:
                            v=t["nodes"][e["target"]]
                            change=int(e["next_used"])-int(used)
                            check(v["spent"]-node["spent"]==change and v["credit"]-node["credit"]==e["delta"],
                                  "账目不能归纳保持")
                            check(here+b*change>ranks[kind][e["target"]],"下降秩失效")
            w=info["example"] if mode=="strategy" else info["tight"]
            if w is None:continue
            check(w["length"]<=info["upper"] and (mode=="strategy" or w["length"]==info["upper"]),"见证越界")
            def milestone(s,i):
                missing=[k for k in parts if s[k] not in accepted]
                check(bool(missing)==(i<w["length"]),"记录的首次达标位置有误")
                if missing and mode=="strategy":
                    k=missing[0]
                    x=parts[k]
                    j=policy[x["type"],s[k],s[token]]
                    check(w["steps"][i]["op"]==x["ops"][j],"执行未遵循给出的策略")
            replay(w,milestone)
    if r.get("diagnostic"):
        q=r["diagnostic"]
        target=core.compile_pred(r["query"]["target"],{"$":m["state"]},"$")
        if q.get("witness"):check(target(replay(q["witness"])),"附加查询见证错误")
        if q.get("terminal_counterexample"):
            s=replay(q["terminal_counterexample"],lambda s,i:check(not target(s),"反证途中经过目标"))
            check(not any(guard(s,{}) and rule["decision"]=="allow" for rules in compiled[2].values()
                          for rule,guard,_ in rules),"附加查询反例尚未停止")
    return dict(constructed_paths=paths,replayed_steps=steps,states=c["states"],objectives=len(p["games"]))


def matrix(r):
    s=r["scopes"][-1]
    live=s["reachable"]
    rows=defaultdict(list)
    for row in s["matrix"]:rows[row["src"]].append(row)
    def agg(values,universal=False):
        if not values:return -1
        if universal:return -1 if -1 in values else max(values)
        return min((v for v in values if v>=0),default=-1)
    h=s["halt"]
    rank=h["ranks"]
    for i in live:
        nxt=[rank[str(t)] for row in rows[i] for t in row["targets"]]
        expected=agg([-1 if v<0 else v+1 for v in nxt],True) if nxt else 0
        check(expected==rank[str(i)],"全流程终止秩有误")
    bound=agg([rank[str(i)] for i in s["initial"]],True)
    check(h["all_stop"]==(bound>=0) and h["upper"]==(None if bound<0 else bound),"停机结论不一致")
    path=h["longest"] if h["all_stop"] else h["prefix"]+h["cycle"]
    if path:
        state=path[0]["src"]
        check(state in s["initial"],"停机路径未从初态出发")
        for e in path:
            check(state==e["src"] and any(row["op"]==e["op"] and row["context"]==e["context"] and
                  e["dst"] in row["targets"] for row in rows[state]),"停机路径断裂")
            state=e["dst"]
    if bound<0:check(path and h["cycle"] and state==h["cycle"][0]["src"],"循环没有闭合")
    else:check(len(path)==bound,"最长路径与停机秩不符")
    for k,g in s["games"].items():
        goal=r["model"]["goals"][k]
        costs=goal.get("durations")
        radix=g["time_radix"] or 1
        for mode,values in g["ranks"].items():
            for i in live:
                solved=values[str(i)]
                if i in g["targets"]:
                    check(solved==0,"目标秩须为零")
                    continue
                choices=defaultdict(list)
                all_edges=[]
                for row in rows[i]:
                    ctx=s["contexts"][row["context"]]
                    command=(row["op"],core.canonical({f:ctx[f] for f in goal.get("control",[])}))
                    if not row["targets"]:choices[command].append(-1)
                    for t in row["targets"]:
                        tick=1+(radix*costs[row["rules"][0]][int(mode!="possible")] if costs else 0)
                        n=values[str(t)]
                        v=-1 if n<0 else n+tick
                        choices[command].append(v)
                        all_edges.append(v)
                if mode=="strategy":
                    opts={cmd:agg(v,True) for cmd,v in choices.items()}
                    expected=agg(list(opts.values()))
                    if expected>=0:
                        choice=g["policy"][str(i)]
                        check(opts[choice["op"],core.canonical(choice["choose"])]==expected,"策略不能兑现界限")
                else:expected=agg(all_edges,mode=="inevitable")
                check(solved==expected,"进度固定点不成立")
            worst=agg([values[str(i)] for i in g["roots"]],True)
            check(g["bounds"][mode]==(None if worst<0 else worst//radix),"起点最坏界不一致")
    return dict(states=len(live),objectives=len(s["games"]),halt_witness_steps=len(path))


def plan(r,name):
    """Exact shortest deterministic schedule from the initial state of a certified product."""
    check(r["format"] in (5,6) and r["backend"]=="product" and r["complete"] and not r["blockers"]
          and r.get("seal")==core.digest({k:v for k,v in r.items() if k!="seal"}),"只接受通过冻结的第五、六版精确分解")
    m=r["model"]
    c=r["product"]["closure"]
    phases=set(r["profile"]["objectives"][name]["accept"])
    # Local BFS paths are shortest. An external resource user can only remove moves.
    # Min-plus combination has only two columns, resource unused and resource spent.
    dp={0:0}
    parents=[]
    for k,x in c["parts"].items():
        t=c["types"][x["type"]]
        nodes=t["nodes"]
        check(len(nodes[c["initial"][k]]["path"])==0,"初始距离有误")
        for e in t["rows"]:
            if e["decision"]!="allow":continue
            n=nodes[e["stage"]]
            if n["spent"]>int(e["used"]):continue
            check(len(nodes[e["target"]]["path"])<=len(n["path"])+1,"局部最短距离的下界不成立")
        nxt={}
        back={}
        for used,d in dp.items():
            for p,v in nodes.items():
                after=used+v["spent"]
                if p not in phases or after>1:continue
                length=d+len(v["path"])
                if after not in nxt or length<nxt[after]:
                    nxt[after]=length
                    back[after]=(used,p)
        check(nxt,"不存在满足这些局部目标的组合")
        dp=nxt
        parents.append((k,back))
    u=min(dp,key=lambda j:(dp[j],j))
    bound=dp[u]
    chosen={}
    for k,back in reversed(parents):
        u,p=back[u]
        chosen[k]=p
    s=c["initial"].copy()
    steps=[]
    for used in (0,1):
        for k,x in c["parts"].items():
            t=c["types"][x["type"]]
            node=t["nodes"][chosen[k]]
            if node["spent"]!=used:continue
            for j in node["path"]:
                op=x["ops"][j]
                rows=[e for e in t["rows"] if e["stage"]==s[k] and e["used"]==s[c["token"]] and e["op"]==j]
                check(len(rows)==1 and rows[0]["decision"]=="allow","最短方案的动作不可执行")
                e=rows[0]
                target={k:e["target"],c["token"]:e["next_used"],c["counter"]:s[c["counter"]]+e["delta"]}
                steps.append(dict(op=op,rule=m["operations"][op][e["rule"]]["id"],
                                  set={f:v for f,v in target.items() if v!=s[f]}))
                s.update(target)
    w=dict(steps=steps,length=bound,end=s)
    walk(m,core.prepare(m),c["initial"],w)
    check(all(s[k] in phases for k in c["parts"]),"最短路径未达到完整目标")
    return dict(seal=r["seal"],objective=name,minimum=bound,by_spent={str(k):v for k,v in dp.items()},witness=w)


def audit(r,source=None,*,counterexample=False):
    if counterexample:
        check(r["format"]==6 and source and "seal" not in r and not r["complete"] and
              r.get("audit",{}).get("complete") and r["audit"]["issues"] and r["blockers"],
              "只接受尚未完成证明但已完成独立公理审查的失败记录，必须附原模型")
    check(counterexample or (r["format"] in (5,6) and (r["complete"] or (r["format"]==6 and r.get("inconsistent_start")))),
          "需要已完成的第五、六版证明或第六版初态冲突证据")
    if "seal" in r:
        check(not r["blockers"] and r["seal"]==core.digest({k:v for k,v in r.items() if k!="seal"}),"摘要或冻结条件不符")
    if source:
        data=source.read_bytes()
        check(hashlib.sha256(data).hexdigest()==r["inputs"]["model"] and
              core.canonical(json.loads(data.decode("utf-8-sig"),object_pairs_hook=core.unique))==core.canonical(r["model"]),
              "原模型与记录不符")
    compiled=core.prepare(r["model"])
    result={}
    if r["complete"]:result=compressed(r,compiled) if r["backend"]=="product" else matrix(r)
    if r["format"]==6:
        import axiom_replay
        result["axioms"]=axiom_replay.replay(r,compiled)
    if counterexample:
        result.update(scope="counterexample_only",proof_complete=False)
    return dict(locked="seal" in r,blockers=r["blockers"],**result)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("proof",type=Path)
    ap.add_argument("--counterexample",action="store_true",help="只重放未决证明中已完成审查的反例，不能据此通过")
    ap.add_argument("--model",type=Path)
    ap.add_argument("--axioms",type=Path,help="复核独立审查输入的原始字节和内容")
    ap.add_argument("--plan",help="从精确闭包推导指定收尾目标的最短初态方案，写到 --out")
    ap.add_argument("--out",type=Path)
    args=ap.parse_args()
    try:
        r=json.loads(args.proof.read_text(encoding="utf-8-sig"),object_pairs_hook=core.unique)
        if args.counterexample:
            check(not args.plan and ("axioms" not in r["inputs"] or args.axioms),
                  "不能同时求方案，若有独立依据请附 --axioms")
        if args.axioms:
            data=args.axioms.read_bytes()
            check(not args.plan and r["format"]==6 and "axioms" in r["inputs"] and
                  hashlib.sha256(data).hexdigest()==r["inputs"]["axioms"] and
                  core.canonical(json.loads(data.decode("utf-8-sig"),object_pairs_hook=core.unique))
                  ==core.canonical(r["axioms"]),"独立审查文件与记录不符，或模式不适用")
        if args.plan:
            check(args.out and not args.model,"推导最短方案时指定 --out 新文件，--model 用于复核模式")
            result=plan(r,args.plan)
            with args.out.open("x",encoding="utf8") as f:
                json.dump(result,f,ensure_ascii=False,indent=2)
                f.write("\n")
            print(args.plan,result["minimum"],"steps")
        else:
            check(args.out is None,"--out 只用于最短方案")
            print(json.dumps(audit(r,args.model,counterexample=args.counterexample),ensure_ascii=False))
            if args.counterexample:sys.exit(3)
    except (ValueError,TypeError,KeyError,IndexError,OSError) as exc:
        print("复核失败",exc,file=sys.stderr)
        sys.exit(2)
