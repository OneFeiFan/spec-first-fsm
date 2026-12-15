"""Finite policy identification with partial observations and adversarial outcomes."""
import argparse
from collections import deque, defaultdict
from itertools import combinations
import json
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as need


def read(file):
    return json.loads(file.read_text(encoding="utf-8-sig"), object_pairs_hook=core.unique)


class Limit(Exception):
    pass


class Budget:
    def __init__(self, limit):
        self.limit = limit
        self.used = 0

    def take(self, n=1):
        if self.limit - self.used < n:
            raise Limit
        self.used += n


def combine(spec):
    """Tag worlds so that no hidden mode is accidentally collapsed before observation."""
    core.keys(spec, "name scenario actions worlds", "evidence notes provenance")
    actions = spec["actions"]
    need(core.label(spec["name"]) and core.label(spec["scenario"]), "缺少共同场景")
    need(isinstance(actions,dict) and actions and isinstance(spec["worlds"],dict), "缺少动作或可能世界")
    extra = spec.get("evidence", {})
    need(isinstance(extra,dict) and set(extra)<set(actions)
         and all(map(core.label,extra.values())), "需保留至少一个不依赖补证的动作")
    need(all(core.label(k) and core.label(v) for k,v in actions.items())
         and len(set(actions.values()))==len(actions), "动作名和对外描述应清晰且可区分")
    initial, edges, classes = set(), {}, {}
    for wid, w in spec["worlds"].items():
        core.keys(w, "class history start table")
        need(core.label(wid) and core.label(w["class"]) and core.label(w["history"]),
             "缺少待区分的类别或形成这一假设的历史")
        table = w["table"]
        need(isinstance(table,dict) and isinstance(w["start"],list) and w["start"]
             and set(w["start"])<=set(table), "初态不在范围内")
        classes[wid] = w["class"]
        initial.update((wid,s) for s in w["start"])
        for src, row in table.items():
            need(core.label(src) and isinstance(row,dict) and set(row)==set(actions),
                 "各隐藏状态须列全同一组可尝试的动作。未获准也要写实际可见的回执")
            for op, outcomes in row.items():
                need(isinstance(outcomes,dict) and outcomes, "动作不能没有后果")
                move = edges[wid,src,op] = {}
                for obs, targets in outcomes.items():
                    need(core.label(obs) and isinstance(targets,list) and targets and
                         set(targets)<=set(table), "观察或后继无效")
                    move[obs] = frozenset((wid,t) for t in targets)
    need(len(set(classes.values()))>=2, "至少需要两种不同的可能解释")
    return frozenset(initial), edges, classes


def explore(spec, budget):
    first, transitions, classes = combine(spec)
    queue, seen = deque([first]), {first:0}
    graph = []
    while queue:
        belief = queue.popleft()
        node = dict(worlds=sorted(map(list,belief)), labels=sorted({classes[w] for w,_ in belief}), moves={})
        graph.append(node)
        if len(node["labels"]) == 1:
            continue
        for op in spec["actions"]:
            branches = defaultdict(set)
            for w,s in belief:
                for obs, dest in transitions[w,s,op].items():
                    budget.take(len(dest))
                    branches[obs].update(dest)
            node["moves"][op]={}
            for obs, dest in sorted(branches.items()):
                group = frozenset(dest)
                if group not in seen:
                    seen[group] = len(seen)
                    queue.append(group)
                node["moves"][op][obs] = seen[group]
    return graph


def minimum(graph, allowed, budget):
    """Least fixed point via reverse hyperedges, not a clairvoyant per-world strategy."""
    rank, choose, pending, reverse = {}, {}, {}, defaultdict(list)
    for i,node in enumerate(graph):
        if len(node["labels"]) == 1:
            rank[i] = 0
        for op in allowed:
            if op not in node["moves"]:
                continue
            dest = set(node["moves"][op].values())
            budget.take(1+len(dest))
            pending[i,op] = len(dest)
            for j in dest:
                reverse[j].append((i,op))
    queue = deque(rank)
    while queue:
        j = queue.popleft()
        for i,op in reverse[j]:
            if i in rank:
                continue
            pending[i,op] -= 1
            if pending[i,op] == 0:
                rank[i] = rank[j]+1
                choose[i] = op
                queue.append(i)
    return rank, choose


def resolve(graph, allowed, budget):
    rank, choose = minimum(graph, allowed, budget)
    parent, queue = {0:None}, deque([0])
    original = len(graph[0]["labels"])
    shortest, split = None, None
    while queue:
        i = queue.popleft()
        n = len(graph[i]["labels"])
        if split is None and n < original:
            split = i
        if n == 1:
            if shortest is None:
                shortest = i
            continue
        for op in allowed:
            for obs,j in graph[i]["moves"][op].items():
                budget.take()
                if j not in parent:
                    parent[j] = (i, op, obs)
                    queue.append(j)

    def path(i):
        if i is None:
            return None
        result = []
        while parent[i] is not None:
            prev,op,obs = parent[i]
            result.append({"from":prev,"op":op,"seen":obs,"to":i})
            i = prev
        return result[::-1]

    policy, escape = {}, {}
    for i in parent:
        if i in rank:
            if rank[i]:
                op = choose[i]
                policy[str(i)] = dict(action=op, after=graph[i]["moves"][op], worst=rank[i])
        else:
            # For each action an adversary can keep the observation ambiguous.
            escape[str(i)] = {op:next(obs for obs,j in graph[i]["moves"][op].items() if j not in rank)
                              for op in allowed}
    status = ("guaranteed" if 0 in rank else "possible" if shortest is not None
              else "partial" if split is not None else "indistinguishable")
    return dict(status=status, worst=rank.get(0), identify=path(shortest), split=path(split),
                policy=policy, obstruction=escape, reached=len(parent))


def analyze(spec, cap):
    budget, start = Budget(cap), perf_counter()
    try:
        graph = explore(spec, budget)
        extra = list(spec.get("evidence", {}))
        base = [x for x in spec["actions"] if x not in extra]
        current = resolve(graph, base, budget)
        report = dict(status=current["status"], current=current, graph=graph,
                      minimum_extra=[], extra_complete=True)
        if extra and current["status"] != "guaranteed":
            # Only exhibit a minimum when all strictly smaller sets were exhausted.
            try:
                for size in range(1,len(extra)+1):
                    winners = []
                    for subset in combinations(extra,size):
                        budget.take()
                        moves = [*base, *subset]
                        rank, _ = minimum(graph, moves, budget)
                        if 0 in rank:
                            winners.append(dict(add=list(subset), plan=resolve(graph,moves,budget)))
                    if winners:
                        report["minimum_extra"] = winners
                        break
            except Limit:
                report["extra_complete"] = False
                report["minimum_extra"] = []
    except Limit:
        report = dict(status="unknown", reason="搜索或策略预算用尽，未判等价，也未判可恢复")
    report.update(work=budget.used, budget=cap, elapsed_ms=round((perf_counter()-start)*1000,3))
    return report


def page(spec, answer):
    out = ["# "+spec["name"],"",spec["scenario"],""]
    if answer["status"] == "unknown":
        return "\n".join(out+[answer["reason"]])+"\n"
    plan = answer["current"]
    out += [dict(guaranteed=f"无论得到哪种允许的回复，最迟 {plan['worst']} 步可以判定。",
                 possible="存在能判定的回复，但不能保证每次都能判定。",
                 partial="可以排除一部分解释，没有能唯一判定的路径。",
                 indistinguishable="在当前允许的操作和可见记录下，各种解释无法区分。")[plan["status"]],""]
    if plan["split"]:
        out.extend(["## 最早会出现差异的操作",""])
        for i,edge in enumerate(plan["split"],1):
            out.append(f"{i}. {spec['actions'][edge['op']]}。可能看到“{edge['seen']}”。")
        out += ["","该路径下仍可能是 "+"、".join(answer["graph"][edge['to']]["labels"])+"。",""]
    if plan["status"] == "guaranteed":
        out += ["第一步可以选择“"+spec["actions"][plan["policy"]["0"]["action"]]+"”。之后按实际回复选择，详见策略记录。",""]
    else:
        out += ["## 暂时不能自动裁决",""]
        for w in spec["worlds"].values():
            out.append("- "+w["history"])
        out += ["","这些是推演用的可能历史。操作人员只知道共同情境和当时看到的回复。没有足够依据时保留待核状态，暂停不可逆操作。",""]
        if not answer["extra_complete"]:
            out += ["补证比较未完成，不能认定哪种办法最省。"]
        elif answer["minimum_extra"]:
            out += ["## 如果还能取得额外凭据","",
                    "按不同补证动作的种类计数。以下任一组在所列假设下足够，真实凭据是否可获得仍需核实。",""]
            for row in answer["minimum_extra"]:
                out.append("- "+"。同时需要".join(spec["evidence"][x] for x in row["add"]))
        else:
            out += ["已列的额外手段不足以给出保证。"]
    return "\n".join(out+["","结论只适用于声明的有限模型。未采纳规则，未生成合同。",""])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--budget",type=int,default=200000)
    args=p.parse_args()
    need(args.budget>0 and not args.out.exists(),"需要正预算和新目录")
    spec=read(args.case)
    answer=analyze(spec,args.budget)
    answer.update(input=core.digest(spec),version=1)
    answer["seal"]=core.digest(answer)
    args.out.mkdir(parents=True)
    (args.out/"study.json").write_bytes(args.case.read_bytes())
    (args.out/"analysis.json").write_text(json.dumps(answer,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    (args.out/"report.md").write_text(page(spec,answer),encoding="utf8")
    print(answer["status"],len(answer.get("graph",[])),answer.get("current",{}).get("worst"))
    return 3 if answer["status"]=="unknown" or not answer["extra_complete"] else 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,TypeError,RecursionError) as exc:
        print("输入无效",exc,file=sys.stderr)
        sys.exit(2)
