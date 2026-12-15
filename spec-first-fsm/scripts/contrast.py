"""Compare completed finite matrices offline. Observations never authorize a freeze."""
import argparse
from collections import deque
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_only as core
from spec_only import require as check


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=core.unique)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def name(value):
    return value if isinstance(value, str) else core.canonical(value)


class Matrix:
    def __init__(self, data, *, hypotheses=False):
        check(data["backend"] == "matrix" and data["format"] == 6 and data["complete"],
              "需要第六版完整矩阵及求解记录")
        audit = data["audit"]
        check(audit["complete"] and audit["consistent"] and not audit["filtered"]
              and not audit["initial"].get("filtered"),
              "公理审查未完成、不一致或有过滤掉的状态，请查看审查记录")
        if audit["issues"]:
            pending = "独立审查依据尚未确认"
            check(audit["issues"] == [pending] and data.get("axioms", {}).get("assumed") is True
                  and pending in data["blockers"],
                  "公理审查仍有其他问题，请检查 audit.issues")
            check(hypotheses, "独立审查依据尚未确认。仅比较候选时可加 --hypotheses，不能作为批准依据")
        s = data["scopes"][-1]
        check(s["scope"] == "full" and s["certificate"]["complete"], "缺少全域核对")
        self.states, self.initial = s["states"], s["initial"]
        self.notes = data["blockers"]
        self.goals = s["goals"]
        self.games = s["games"]
        self.ops = set(data["model"]["operations"])
        self.contexts = [core.canonical(c) for c in s["contexts"]]
        check(len(set(self.contexts)) == len(self.contexts), "重复上下文")
        self.rows = {}
        for row in s["matrix"]:
            key = (row["src"], row["op"], self.contexts[row["context"]])
            check(key not in self.rows, "重复的操作行")
            self.rows[key] = row
        check(len(self.rows) == len(self.states)*len(self.ops)*len(self.contexts)
              == s["certificate"]["checked_rows"], "矩阵行数不符")

    def start(self, where):
        def matches(state):
            return all(k in state and core.canonical(state[k]) == core.canonical(v)
                       for k, v in where.items())
        starts = [i for i in self.initial if matches(self.states[i])]
        check(len(starts) == 1, "每条政策需能选出唯一初态")
        return starts[0]

    def step(self, src, op, ctx):
        row = self.rows[src, op, ctx]
        if row["decision"] == "deny" and not row["targets"]:
            return "deny", src
        if row["decision"] == "allow" and len(row["targets"]) == 1:
            return "allow", row["targets"][0]
        raise Incomplete(f"{op} 存在未决或多个允许后继，不能代选")


class Incomplete(Exception):
    pass


class Study:
    def __init__(self, file, *, hypotheses=False):
        b = self.spec = read(file)
        core.keys(b, "name scenario policies events observe", "contexts required ask_when")
        self.ask_when=b.get("ask_when")
        if "ask_when" in b:
            core.keys(self.ask_when,"reason op before")
            check(core.label(self.ask_when["reason"]) and self.ask_when["op"] in b["events"]
                  and set(self.ask_when["before"])==set(b["policies"]), "需列出目标动作、每案的前态约束与原因")
        self.events, self.labels = b["events"], b["observe"]
        check(core.label(b["name"]) and core.label(b["scenario"]) and
              isinstance(b["policies"], dict) and len(b["policies"]) >= 2
              and isinstance(self.events, dict) and self.events and isinstance(self.labels, dict),
              "需要场景、事件、观察字段及至少两条政策")
        for event in self.events.values():
            core.keys(event, "action question allow deny")
            check(all(map(core.label, event.values())) and event["allow"] != event["deny"],
                  "请写清实际动作以及获准和拒绝的不同后果")
        self.contexts = {}
        for ctx in b.get("contexts", [{"input": {}, "label": ""}]):
            core.keys(ctx, "input label")
            k = core.canonical(ctx["input"])
            check(k not in self.contexts and ctx["label"] not in self.contexts.values()
                  and (not ctx["input"] or core.label(ctx["label"])), "上下文及人话标签必须可区分")
            self.contexts[k] = ctx["label"]
        self.models, self.initial, cache = {}, {}, {}
        for key, ref in b["policies"].items():
            core.keys(ref, "file sha256 initial")
            check(core.label(key) and isinstance(ref["initial"], dict), "政策名称或初态无效")
            path = (file.parent / ref["file"]).resolve()
            check(path.is_relative_to(file.parent.resolve()) and path.suffix == ".json", "记录必须在材料目录内")
            if path not in cache:
                cache[path] = sha(path), Matrix(read(path), hypotheses=hypotheses)
            digest, m = cache[path]
            check(digest == ref["sha256"], "推演记录与指定摘要不匹配")
            check(m.ops == set(self.events) and set(m.contexts) == set(self.contexts),
                  "动作或上下文不一致，不能静默删掉差异")
            self.models[key] = m
            if self.ask_when:
                fields=self.ask_when["before"][key]
                check(isinstance(fields,dict) and fields and all(
                    any(k in state and core.canonical(state[k])==core.canonical(v) for state in m.states)
                    for k,v in fields.items()), "提问范围有未知字段或值")
            self.initial[key] = m.start(ref["initial"])
            for field, labels in self.labels.items():
                values = {name(state[field]) for state in m.states}
                check(values <= set(labels) and all(map(core.label, labels.values()))
                      and len(set(labels.values())) == len(labels), "可见状态标签缺漏或重名")
        check(len({self.view(k, i) for k, i in self.initial.items()}) == 1,
              "起点已有可见差异，先确认初态")
        self.identity = core.digest(dict(spec=sha(file), engine=sha(Path(__file__)),
                                         core=sha(Path(core.__file__)), hypotheses=hypotheses))

    def screen(self, budget):
        """Reconstruct per-start conflicts, never discard a policy for another start."""
        required = self.spec.get("required", {})
        check(isinstance(required, dict) and all(map(core.label, required.values())),
              "必要目标须注明业务理由")
        rejected = {}
        if not required:
            return rejected
        for key, m in self.models.items():
            bad = {}
            for goal in required:
                g = m.goals[goal]
                check(g["kind"] in ("avoid", "recover"), "仅能筛选已证明的避免及可恢复目标")
                bad[goal] = set(g["targets"] if g["kind"] == "avoid" else g["no_return"])
            # Run through all reachable requests, including those not on a winning path.
            todo = deque([self.initial[key]])
            parent = {self.initial[key]: None}
            failures = {}
            while todo:
                i = todo.popleft()
                for goal, states in bad.items():
                    if i in states and goal not in failures:
                        path, pos = [], i
                        while parent[pos] is not None:
                            edge = parent[pos]
                            path.append(edge)
                            pos = edge["from"]
                        failures[goal] = dict(reason=required[goal], path=path[::-1], state=m.states[i])
                for op in self.events:
                    for ctx in self.contexts:
                        budget -= 1
                        if budget < 0:
                            raise Incomplete("筛选超过预算，保留未决")
                        _, j = m.step(i, op, ctx)
                        if j not in parent:
                            parent[j] = {"from":i,"to":j,"op":op,"context":json.loads(ctx)}
                            todo.append(j)
            for goal in required:
                if (m.goals[goal]["kind"] == "recover" and
                    not set(m.games[goal]["roots"]).intersection(parent)):
                    raise Incomplete("候选缺少可达的恢复起点，请核对适用范围")
            if failures:
                rejected[key] = failures
        return rejected

    def view(self, key, pos):
        return tuple(labels[name(self.models[key].states[pos][field])]
                     for field, labels in self.labels.items())

    def advance(self, keys, state, op, ctx):
        dest, groups, edges = [], {}, {}
        for key, src in zip(keys, state):
            kind, dst = self.models[key].step(src, op, ctx)
            dest.append(dst)
            edges[key] = [src, kind, dst]
            groups.setdefault((kind, self.view(key, dst)), []).append(key)
        opts = []
        for (kind, view), members in groups.items():
            opts.append(dict(decision=kind, outcome=self.events[op][kind],
                             visible=list(view), policies=members))
        check(len({(x["outcome"], tuple(x["visible"])) for x in opts}) == len(opts),
              "结果描述重合，请补可观察区别")
        step = dict(op=op, context=json.loads(ctx), actor=self.contexts[ctx],
                    action=self.events[op]["action"], edges=edges, options=opts)
        return tuple(dest), step

    def relevant(self,keys,node,op):
        cond=self.ask_when
        if not cond:return True
        return op==cond["op"] and all(
            core.canonical(self.models[k].states[src][field])==core.canonical(v)
            for k,src in zip(keys,node) for field,v in cond["before"][k].items())

    def shortest(self, keys, limit):
        start = tuple(self.initial[k] for k in keys)
        todo, previous = deque([start]), {start: None}
        steps = 0
        try:
            while todo:
                node = todo.popleft()
                for op in self.events:
                    for ctx in self.contexts:
                        if steps >= limit:
                            raise Incomplete("达到同步搜索预算，不能判为等价")
                        steps += 1
                        dst, change = self.advance(keys, node, op, ctx)
                        if len(change["options"]) > 1:
                            if not self.relevant(keys,node,op):continue
                            path = [change]
                            while previous[node] is not None:
                                node, edge = previous[node]
                                path.append(edge)
                            return dict(status="ask", trace=path[::-1], length=len(path), explored=steps)
                        if dst not in previous:
                            previous[dst] = (node, change)
                            todo.append(dst)
        except Incomplete as exc:
            return dict(status="unknown", reason=str(exc), explored=steps)
        return dict(status="no_example" if self.ask_when else "indistinguishable", explored=steps, states=len(previous))

    def replay(self, keys, result):
        node = tuple(self.initial[k] for k in keys)
        for i, step in enumerate(result["trace"], 1):
            if i==result["length"]:check(self.relevant(keys,node,step["op"]),"末步不在指定情境")
            node, actual = self.advance(keys, node, step["op"], core.canonical(step["context"]))
            check(step == actual and (len(step["options"]) > 1) == (i == result["length"]),
                  "区分路径不能逐步复现")
        check(result["length"] == len(result["trace"]) > 0, "路径长度不符")


def report(study, record):
    result = record["result"]
    page = ["# " + study.spec["name"], "", study.spec["scenario"], ""]
    if record.get("hypotheses"):
        page += ["按假设比较。用于确认分歧，业务规则仍待决定。", ""]
    if study.ask_when:page += [study.ask_when["reason"],""]
    if result["status"] == "ask":
        path = result["trace"]
        for step in path[:-1]:
            phrase=step["actor"]+step["action"]
            opt=step["options"][0]
            repeated=opt["decision"]=="allow" and opt["outcome"] in (step["action"], "可以"+step["action"])
            page.append("- "+phrase+("。" if repeated else "。"+opt["outcome"]+"。"))
        change = path[-1]
        question=study.events[change["op"]]["question"]
        context=change["actor"]+change["action"]
        page += ["", question if context in question else context+"。"+question, ""]
        options = change["options"]
        for i, opt in enumerate(options, 1):
            peers = [x for x in options if x["decision"] == opt["decision"]]
            differences = [v for j,v in enumerate(opt["visible"])
                           if len({x["visible"][j] for x in peers}) > 1]
            page.append(f"{i}. " + "，".join([opt["outcome"], *differences]))
        page += ["", "也可以补充其他处理方式，或留待以后决定。"]
    elif result["status"] == "unknown":
        page.append(result["reason"])
    else:
        page.append(dict(review="只剩一种候选，请核对适用范围和反例。",
                         no_example="在这项限制下没有共同的可区分例子。放宽题设或先处理更早的分歧，不能推断各方案等价。",
                         conflict="没有候选能满足指定约定。请查看 conflicts.md 的具体路径。",
                         indistinguishable="在指定动作和观察范围内无法区分。请检查有没有漏掉的结果或角色。",
                         revise="原话超出候选，需另开修订并保留原话。", deferred="已暂缓，原候选全部保留。")[result["status"]])
    page += ["", "仅作条件推演。未冻结规范。"]
    return "\n".join(page) + "\n"


def conflicts(study, excluded):
    lines = ["# 未保留的候选", ""]
    for key, failures in excluded.items():
        lines.extend(["## "+key, ""])
        for item in failures.values():
            parts = [study.contexts[core.canonical(x["context"])] + study.events[x["op"]]["action"]
                     for x in item["path"]]
            lines.extend([" → ".join(parts) or "初态", "", "违反的要求　"+item["reason"], ""])
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--prev", type=Path)
    ap.add_argument("--quote")
    ap.add_argument("--hypotheses", action="store_true", help="只比较候选，保留未确认的独立审查依据")
    ap.add_argument("--budget", type=int, default=50000, help="maximum product transitions")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--choose", type=int)
    group.add_argument("--defer", action="store_true")
    group.add_argument("--other", action="store_true")
    group.add_argument("--replay", type=Path)
    args = ap.parse_args()
    study = Study(args.case.resolve(), hypotheses=args.hypotheses)
    active = list(study.models)
    history, parent, result, excluded = [], None, None, {}
    check(args.budget > 0, "预算必须为正")
    if args.prev or args.replay:
        folder = args.prev or args.replay
        old = read(folder / "round.json")
        check(old["seal"] == core.digest({k:v for k,v in old.items() if k != "seal"})
              and old["identity"] == study.identity, "旧轮或材料已改变，不能继承")
        check(old["question_sha256"] == sha(folder/"next.md"), "提问页已变更，请先核对选项")
        check(old["result"]["status"] == "ask", "仅能接续或重放有区分路径的轮次")
        active, history, parent = old["active"], old["history"], old["seal"]
        excluded = old.get("excluded", {})
        study.replay(active, old["result"])
        if args.replay:
            check(not (args.prev or args.quote or args.out), "重放不能同时写入")
            print("replayed", old["result"]["length"], parent)
            return 0
        check(core.label(args.quote), "必须保留回答原话")
        opts = old["result"]["trace"][-1]["options"]
        if args.other or args.defer:
            result = dict(status="revise" if args.other else "deferred")
        else:
            check(args.choose is not None and 1 <= args.choose <= len(opts), "需要当轮可行的编号")
            active = opts[args.choose-1]["policies"]
        history = history + [dict(parent=parent, quote=args.quote, option=args.choose,
                                  disposition=result["status"] if result else "conditional",
                                  remaining=active)]
    else:
        check(args.choose is None and not (args.quote or args.defer or args.other), "需要给出上一轮")
        try:
            excluded = study.screen(args.budget)
            active = [k for k in active if k not in excluded]
        except Incomplete as exc:
            result = dict(status="unknown", reason=str(exc))
    check(args.out and not args.out.exists(), "输出须为新目录")
    if not active:
        result = dict(status="conflict")
    elif not result:
        result = dict(status="review") if len(active)==1 else study.shortest(active, args.budget)
    if result["status"] == "ask":
        study.replay(active, result)
    data = dict(format=8, identity=study.identity, candidates=study.spec["policies"],
                ask_when=study.ask_when,
                hypotheses=args.hypotheses, adopted=False, acceptance=False,
                active=active, previous=parent, history=history, result=result, frozen=False, excluded=excluded,
                source_blockers={k:m.notes for k,m in study.models.items()})
    page = report(study, data).encode("utf8")
    data["question_sha256"] = hashlib.sha256(page).hexdigest()
    data["seal"] = core.digest(data)
    args.out.mkdir(parents=True)
    if excluded:
        (args.out/"conflicts.md").write_text(conflicts(study, excluded), encoding="utf8")
    (args.out/"next.md").write_bytes(page)
    (args.out/"round.json").write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n",encoding="utf8")
    print(result["status"], len(active), "candidates", result.get("length", 0), "steps")
    return {"unknown":3,"conflict":1}.get(result["status"], 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, OSError, ValueError, IndexError, RecursionError, Incomplete) as exc:
        sys.exit(f"无法比较。{exc}")
