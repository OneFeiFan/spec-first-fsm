"""Finite-domain IC3/PDR for one safety goal and the model's raw invariants.

This consumer of the existing model language never emits a full proof lock.
A certificate contains only finite assignments, not solver commands.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if __name__ == "__main__" and importlib.util.find_spec("z3") is None:
    py = Path.home() / ".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if not py.exists() or py.resolve() == Path(sys.executable).resolve():
        print("需要安装 z3-solver 的 Python 环境", file=sys.stderr)
        sys.exit(2)
    sys.exit(subprocess.call([str(py), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(HERE))
import z3 as z
import spec_only as core
from proof_base import Budget, Unproved, need
from symbolic import language


def read(path):
    data = path.read_bytes()
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=core.unique), hashlib.sha256(data).hexdigest()


def valid(row, dom, partial=False):
    """Range-check certificates, including the bool/int distinction Python erases."""
    need(isinstance(row, dict) and (set(row) <= set(dom) if partial else set(row) == set(dom))
         and all(type(v) is type(dom[k][0]) and v in dom[k] for k, v in row.items()),
         "证据中的字段、类型或取值超出了模型范围")


def get_model(budget, *constraints):
    solver = z.Solver()
    solver.add(*constraints)
    return solver.model() if budget.check(solver) else None


def initial_error(m, goal, budget):
    """Look for a violation that depends only on the initial declaration."""
    _, lit, var, domain, expr = language(z)
    x = var("init_", m["state"])
    bad = [z.Not(expr(r["test"], x)) for r in m["invariants"].values()]
    if goal["kind"] == "avoid":
        bad.append(expr(goal["target"], x))
    if not bad:
        return None
    model = get_model(budget, domain(x, m["state"]), expr(m["initial"]["test"], x), z.Or(*bad))
    if model is None:
        return None
    state = {}
    for k, values in m["state"].items():
        budget.left()
        actual = model.eval(x[k], model_completion=True)
        state[k] = next((v for v in values if lit(v).eq(actual)), None)
        need(state[k] is not None, "原始初态无法按声明值域还原")
    return {"trace": {"initial": state, "steps": []}}


def check_contract(m, goal, budget, coverage):
    """Check permissions and finite results without filtering posts by invariants."""
    _, _, var, domain, expr = language(z)
    dom = m["state"]
    x, y, u = var("pre_", dom), var("post_", dom), var("ctx_", m["context"])
    raw = domain(x, dom)
    need(get_model(budget, raw, expr(m["initial"]["test"], x)) is not None, "原始初态为空")
    need(get_model(budget, domain(y, dom), expr(goal["target"], y)) is not None, "目标在原始值域中为空")
    if goal["kind"] == "forbid":
        need(get_model(budget, raw, domain(u, m["context"]), expr(goal["when"], x, u)) is not None,
             "禁止边的触发条件在原始域中为空")
        valid_target = get_model(budget, domain(y, dom), expr(goal["target"], y),
                                 *[expr(r["test"], y) for r in m["invariants"].values()])
        coverage["legal_target"] = "empty" if valid_target is None else "nonempty"
    legal = z.And(raw, domain(u, m["context"]),
                  *[expr(r["test"], x) for r in m["invariants"].values()])
    for op, branches in m["operations"].items():
        guards = [expr(r["when"], x, u) for r in branches]
        budget.exclude(z.And(legal, z.Not(z.PbEq([(g, 1) for g in guards], 1))), op + " 的分支重叠或未覆盖")
        for r, guard in zip(branches, guards):
            need(r["decision"] != "open", r["id"] + " 尚未确定")
            if r["decision"] != "allow":
                continue
            # Only the write coordinates are existentially quantified.
            keys = r["writes"]
            slots = {k: dom[k] for k in keys}
            yy = {k: y[k] for k in keys}

            def outcome(fields):
                return z.And(domain(fields, slots), expr(r["post"], x, u, {**x, **fields}))

            result = outcome(yy)
            active = z.And(legal, guard)
            exists = z.Exists(list(yy.values()), result) if yy else result
            budget.exclude(z.And(active, z.Not(exists)), r["id"] + " 有允许却无域内后继的情况")
            if not r.get("many", False) and keys:
                alt = var("alt_", slots)
                two = z.And(active, result, outcome(alt), z.Or(*[alt[k] != yy[k] for k in keys]))
                budget.exclude(two, r["id"] + " 有多个原始结果，未声明 many")
            effect = r.get("effect", "change")
            if effect != "either":
                same = z.And(*[x[k] == yy[k] for k in keys])
                bad = same if effect == "change" else z.Not(same)
                budget.exclude(z.And(active, result, bad), r["id"] + " 的原始结果与 effect 声明不符")
    coverage["contract"] = "checked"


class PDR:
    """F0=Init. Higher frames start at true and track excluded finite cubes.

    Each frame is an over-approximation up to its depth. Block full, concrete
    states backwards. Generalize only after proving a block, so every feasible
    obligation chain is itself a concrete trace. No horizon is used as evidence.
    """

    def __init__(self, m, goal, initial, budget, stats):
        self.m, self.initial, self.budget, self.stats = m, initial, budget, stats
        dom, context = m["state"], m["context"]
        strings, self.lit, var, domain, expr = language(z)
        self.domain,self.expr=domain,expr
        x = self.x = var("x_", dom)
        y = self.y = var("y_", dom)
        u = self.u = var("u_", context)
        self.choice = z.Int("branch")
        self.raw = domain(x, dom)
        self.init = z.And(self.raw, expr(m["initial"]["test"], x))
        self.next_init = z.And(domain(y, dom), expr(m["initial"]["test"], y))
        self.rules, edges, forbidden = [], [], []
        writes = {k: [] for k in dom}
        for op, branches in m["operations"].items():
            budget.left()
            for r in branches:
                if r["decision"] != "allow":
                    continue
                chosen = self.choice == len(edges)
                self.rules.append((op, r["id"]))
                edges.append(z.And(chosen, expr(r["when"], x, u), expr(r["post"], x, u, y)))
                for k in r["writes"]:
                    writes[k].append(chosen)
                if goal["kind"] == "forbid" and op in goal["via"]:
                    forbidden.append(chosen)
        # Neither the initial set nor the relation contains invariant filters.
        self.trans = z.And(self.raw, domain(u, context), domain(y, dom), z.Or(*edges),
                           *[z.Or(x[k] == y[k], *writers) for k, writers in writes.items()])
        bad = [z.Not(expr(v["test"], x)) for v in m["invariants"].values()]
        self.bad_edge = None
        if goal["kind"] == "avoid":
            bad.append(expr(goal["target"], x))
        else:
            self.bad_edge = z.And(self.trans, z.Or(*forbidden), expr(goal["when"], x, u),
                                  expr(goal["target"], y))
        self.bad = z.Or(*bad)
        self.inverse = {value: key for key, value in strings.items()}
        self.frames = [None, set()]
        self.clauses = {}
        stats.update(blocks=0, pushes=0, depth=0, core_literals=0, kept_literals=0)

    def decode(self, model, fields, dom):
        def value(expr, example):
            v = model.eval(expr, model_completion=True)
            if type(example) is bool:
                return z.is_true(v)
            return self.inverse[v.as_long()] if type(example) is str else v.as_long()
        return {k: value(fields[k], vals[0]) for k, vals in dom.items()}

    def step(self, model):
        op, rule = self.rules[model.eval(self.choice).as_long()]
        return dict(op=op, rule=rule, context=self.decode(model, self.u, self.m["context"]),
                    after=self.decode(model, self.y, self.m["state"]))

    def match(self, variables, cube):
        return z.And(*[variables[k] == self.lit(v) for k, v in cube])

    def frame(self, i):
        if not i:
            return self.init
        return z.And(self.raw, *[self.clauses[c] for c in sorted(self.frames[i])])

    def predecessor_or_block(self, level, state):
        """Try a predecessor distinct from this state, else learn a relative clause.

        With cube C describing the state, check
          C' and (Init' or (F[level-1] and not C and T)).
        An UNSAT core C0' of C' permits blocking C0 through this level:
        not C0 implies not C, and C0 still excludes all initials.
        """
        cube = tuple(state.items())
        solver = z.Solver()
        pre = z.And(self.frame(level-1), self.trans)
        solver.add(z.Or(self.next_init, z.And(pre, z.Not(self.match(self.x, cube)))))
        tracked = {}
        for i, (field, value) in enumerate(cube):
            tag = z.Bool("track_" + str(i))
            tracked[tag.get_id()] = (field, value)
            solver.assert_and_track(self.y[field] == self.lit(value), tag)
        if self.budget.check(solver):
            model = solver.model()
            need(not z.is_true(model.eval(self.next_init)), "初态的符号编码与谓词不一致")
            return model
        core_ids = {tag.get_id() for tag in solver.unsat_core()}
        part = tuple(pair for tag, pair in tracked.items() if tag in core_ids)
        need(part and core_ids <= tracked.keys(), "无法提取有效阻断子句")
        self.stats["core_literals"] += len(part)
        # A solver core can still pin a counter to a particular value. Try
        # forgetting wider fields first, rechecking both base and step each time.
        reduced = z.Solver()
        for key, _ in sorted(part, key=lambda item: -len(self.m["state"][item[0]])):
            if len(part) == 1:
                break
            sub = tuple(pair for pair in part if pair[0] != key)
            reduced.push()
            reduced.add(self.match(self.y, sub),
                        z.Or(self.next_init, z.And(pre, z.Not(self.match(self.x, sub)))))
            if not self.budget.check(reduced):
                part = sub
            reduced.pop()
        self.clauses[part] = z.Not(self.match(self.x, part))
        for i in range(1, level+1):
            self.frames[i].add(part)
        self.stats["blocks"] += 1
        self.stats["kept_literals"] += len(part)
        return None

    def block(self, model, edge):
        def decode(a):
            return self.decode(a, self.x, self.m["state"])

        stack = [(decode(model), self.step(model) if edge else None)]
        while stack:
            self.budget.left()
            state, _ = stack[-1]
            if self.initial(state):
                return dict(initial=state, steps=[s for _, s in reversed(stack) if s is not None])
            level = len(self.frames) - len(stack)
            need(level > 0, "反向路径没有抵达初态")
            predecessor = self.predecessor_or_block(level, state)
            if predecessor is None:
                stack.pop()
            else:
                stack.append((decode(predecessor), self.step(predecessor)))
        return None

    def run(self):
        while True:
            self.budget.left()
            depth = self.stats["depth"] = len(self.frames)-1
            current = self.frame(depth)
            edge = False
            model = get_model(self.budget, current, self.bad)
            if model is None and self.bad_edge is not None:
                model = get_model(self.budget, current, self.bad_edge)
                edge = True
            if model is not None:
                trace = self.block(model, edge)
                if trace is not None:
                    return {"trace": trace}
                continue
            # Current frame excludes all violations. Propagate learned clauses.
            self.frames.append(set())
            for i in range(1, depth+1):
                frame = self.frame(i)
                for c in sorted(self.frames[i] - self.frames[i+1]):
                    if get_model(self.budget, frame, self.trans, self.match(self.y, c)) is None:
                        self.frames[i+1].add(c)
                        self.stats["pushes"] += 1
                if self.frames[i] == self.frames[i+1]:
                    return {"exclude": [dict(c) for c in sorted(self.frames[i])]}


def check_induction(m, goal, exclusions, budget):
    """Rebuild the three obligations, independently of the PDR frames and relation.

    Here each branch is checked separately by substituting unwritten coordinates
    directly. There is no PDR rule selector or frame disjunction. Both encodings
    use symbolic.language for the expression vocabulary and the same SMT solver.
    """
    need(isinstance(exclusions, list), "归纳证书必须为排除条件列表")
    dom = m["state"]
    for c in exclusions:
        valid(c, dom, partial=True)
    _, lit, var, domain, expr = language(z)
    x, y = var("before_", dom), var("after_", dom)
    u = var("input_", m["context"])

    def invariant(fields):
        return z.And(*[z.Or(*[fields[k] != lit(v) for k, v in c.items()]) for c in exclusions])

    raw = domain(x, dom)
    ind = invariant(x)
    budget.exclude(z.And(raw, expr(m["initial"]["test"], x), z.Not(ind)), "归纳式未覆盖原始初态")
    bad = [z.Not(expr(v["test"], x)) for v in m["invariants"].values()]
    if goal["kind"] == "avoid":
        bad.append(expr(goal["target"], x))
    budget.exclude(z.And(raw, ind, z.Or(*bad)), "归纳式允许违规状态")
    counts = dict(init=1, state_safety=1, consecution=0, edge_safety=0)
    for op, branches in m["operations"].items():
        for r in branches:
            if r["decision"] != "allow":
                continue
            nxt = {k: y[k] if k in r["writes"] else x[k] for k in dom}
            rel = z.And(raw, ind, domain(u, m["context"]), domain(nxt, dom),
                        expr(r["when"], x, u), expr(r["post"], x, u, nxt))
            budget.exclude(z.And(rel, z.Not(invariant(nxt))), r["id"] + " 不能保持归纳式")
            counts["consecution"] += 1
            if goal["kind"] == "forbid" and op in goal["via"]:
                budget.exclude(z.And(rel, expr(goal["when"], x, u), expr(goal["target"], nxt)),
                               r["id"] + " 可能满足禁止的操作条件")
                counts["edge_safety"] += 1
    if goal["kind"] == "forbid":
        # A validating inductive superset can disprove trigger reachability.
        # Membership in that superset on its own is never a witness.
        trigger = z.And(raw, domain(u, m["context"]), expr(goal["when"], x, u))
        if get_model(budget, trigger, ind) is None:
            counts["trigger"] = "excluded_by_certificate"
        elif get_model(budget, trigger, expr(m["initial"]["test"], x)) is not None:
            counts["trigger"] = "possible_at_start"
        else:
            counts["trigger"] = "not_established"
    return counts


def replay(m, goal_id, compiled, trace, budget):
    """Use Python predicates to check each concrete step up to the first failure."""
    initial, inv, actions, goals, _ = compiled
    goal, target, when = goals[goal_id]
    core.keys(trace, "initial steps")
    state = trace["initial"]
    valid(state, m["state"])
    need(initial(state) and isinstance(trace["steps"], list), "反例的起点或步骤不正确")

    def failures(s):
        ids = [key for key, predicate in inv.items() if not predicate(s)]
        if goal["kind"] == "avoid" and target(s):
            ids.append(goal_id)
        return ids

    failed = failures(state)
    used = 0
    for row in trace["steps"]:
        if failed:
            break
        budget.left()
        core.keys(row, "op rule context after")
        op, ctx, nxt = row["op"], row["context"], row["after"]
        valid(nxt, m["state"])
        valid(ctx, m["context"])
        matched = [(r, post) for r, guard, post in actions[op] if guard(state, ctx)]
        need(len(matched) == 1, "反例分支不是唯一适用的分支")
        r, post = matched[0]
        need(r["id"] == row["rule"] and r["decision"] == "allow" and post(state, ctx, nxt)
             and all(state[k] == nxt[k] for k in state if k not in r["writes"]), "反例不符合原始规则")
        failed = failures(nxt)
        if goal["kind"] == "forbid" and op in goal["via"] and when(state, ctx) and target(nxt):
            failed.append(goal_id)
        state = nxt
        used += 1
    need(failed, "反例没有命中违反条件")
    return dict(steps=used, violated=failed)


def adjudicate(m, goal_id, compiled, evidence, budget, generated):
    if "trace" in evidence:
        core.keys(evidence, "trace")
        result = replay(m, goal_id, compiled, evidence["trace"], budget)
        # Outside a failed invariant, the model need not define further steps.
        # Retain only the witnessed prefix. External traces must already be exact.
        steps = evidence["trace"]["steps"]
        if generated:
            del steps[result["steps"]:]
        need(len(steps) == result["steps"], "反例包含首个错误以后的步骤")
        return "counterexample", result
    core.keys(evidence, "exclude")
    result = check_induction(m, m["goals"][goal_id], evidence["exclude"], budget)
    return "proved", result


def analyze(m, goal_id, ms, certificate=None):
    """Run the search or recheck only the supplied certificate. No model lock."""
    budget = Budget(ms)
    compiled = core.prepare(m)
    core.require(goal_id in m["goals"], "找不到指定的目标")
    goal = m["goals"][goal_id]
    warnings = m["questions"] + core.grounding(m)
    states = math.prod(map(len, m["state"].values()))
    cells = states * math.prod(map(len, m["context"].values())) * sum(map(len, m["operations"].values()))
    coverage = dict(contract="not_checked")
    if goal["kind"] == "forbid":
        coverage.update(trigger="not_checked", legal_target="not_checked")
    out = dict(format="pdr-safety-1", backend="pdr", z3=z.get_version_string(), goal=goal_id,
               name=m["name"], version=m["version"], scope=m["scope"], query=goal, coverage=coverage,
               kind=goal["kind"], invariants=list(m["invariants"]), skipped=[k for k in m["goals"] if k != goal_id],
               raw_states=states, matrix_cells=cells, warnings=warnings, status="unknown", search={},
               limit_ms=ms, goal_result="unknown")
    try:
        need(goal["kind"] in ("avoid", "forbid"), "仅支持 avoid 和 forbid 安全目标")
        evidence = certificate if certificate is not None else initial_error(m, goal, budget)
        if (isinstance(evidence, dict) and isinstance(evidence.get("trace"), dict)
                and evidence["trace"].get("steps") == []):
            # Only replay the supplied raw initial state. Never substitute a new
            # witness for an invalid external certificate during --verify.
            warnings.append("此次只核对零步反例，未检查各操作及后续行为。")
            pending = [r["id"] for rows in m["operations"].values() for r in rows if r["decision"] == "open"]
            if pending:
                warnings.append("仍未决定的操作分支有 " + "、".join(pending) + "。")
        else:
            check_contract(m, goal, budget, coverage)
            if evidence is None:
                evidence = PDR(m, goal, compiled[0], budget, out["search"]).run()
        status, verification = adjudicate(m, goal_id, compiled, evidence, budget, certificate is None)
        budget.left()
        if goal["kind"] == "forbid":
            if coverage["legal_target"] == "empty":
                warnings.append("满足不变量的目标状态为空。请核对目标和不变量，避免把空真当作有效保护。")
            if status == "proved":
                coverage["trigger"] = verification["trigger"]
                if coverage["trigger"] == "excluded_by_certificate":
                    warnings.append("归纳式排除了所有触发条件。禁止边空真，无法证明在实际请求中会生效。")
                elif coverage["trigger"] == "not_established":
                    warnings.append("归纳式允许触发条件，但未证明有路径抵达。须另验触发场景，避免空真。")
            elif goal_id in verification["violated"]:
                coverage["trigger"] = "witnessed"
        if status == "proved" and warnings:
            status = "conditional"
        out.update(status=status, evidence=evidence, verification=verification)
        if status != "counterexample" or goal_id in verification["violated"]:
            out["goal_result"] = status
    except Unproved as exc:
        out["reason"] = str(exc)
    out["stats"] = budget.stats()
    return out


def report(m, r):
    goal_id = r["goal"]
    names = {"proved": "在声明模型内，归纳证书已复核", "conditional": "已有归纳证明，适用条件仍须核实",
             "counterexample": "找到并重放了一条违规路径", "unknown": "未决"}
    rows = ["# " + names[r["status"]], "",
            f"范围为 {m['name']}（版本 {m['version']}）中的 {goal_id}（{r['kind']}）和模型不变量。",
            "", f"包含 {m['scope']['inside']}", "", f"未包含 {m['scope']['outside']}",
            "", "原始初态和允许后继不按不变量过滤。本次核对的目标表达式如下。", "",
            "~~~json", core.canonical(r["query"]), "~~~",
            "", "只针对完整值域中的指定安全要求。没有证明其余目标、终止、策略或业务完整性，不能用来冻结规范。"]
    if r["kind"] == "forbid":
        trigger = {"not_checked": "未核对触发条件是否可达。",
                   "possible_at_start": "至少一种原始初态和输入满足触发条件。",
                   "excluded_by_certificate": "归纳证书已排除触发条件。",
                   "not_established": "触发条件在归纳式内可满足，实际可达性未知。",
                   "witnessed": "重放路径已命中禁止边。"}[r["coverage"]["trigger"]]
        legal = {"not_checked": "未核对目标与不变量是否相容。",
                 "empty": "在符合全部不变量的状态中找不到目标。",
                 "nonempty": "目标与不变量相容，单凭这一点无法断定目标可达。"}[r["coverage"]["legal_target"]]
        rows.extend(["", "## 触发条件与可达性", "", trigger + legal,
                     "", "没有枚举全部可达状态，也没有验证业务方一定会发起请求。"])
    if r["skipped"]:
        rows.extend(["", "本次未检查的目标有 " + "、".join(r["skipped"]) + "。"])
    if r["status"] == "unknown":
        rows.extend(["", r["reason"]])
    elif r["status"] == "counterexample":
        trace = r["evidence"]["trace"]
        states = [trace["initial"]] + [s["after"] for s in trace["steps"]]
        failed = r["verification"]["violated"]
        rows.extend(["", "首处违反 " + "、".join(failed) + "。路径按原始规则重放，未保证最短。"])
        if goal_id not in failed:
            rows.extend(["", "先遇到不变量破坏，所选目标本身仍未决。"])
        rows.extend(["", "起点为 " + core.canonical(states[0]), ""])
        for i, step in enumerate(trace["steps"], start=1):
            diff = {k: v for k, v in states[i].items() if states[i-1][k] != v}
            rows.append(f"{i}. {step['op']}（{step['rule']}），输入 {core.canonical(step['context'])}，"
                        f"变化 {core.canonical(diff)}")
    else:
        n = len(r["evidence"]["exclude"])
        count = r["verification"]["consecution"]
        rows.extend(["", f"归纳式排除了 {n} 组取值。重新核验了初态覆盖、{count} 条允许分支的保持性和违规排除。"])
    if r["warnings"]:
        rows.extend(["", "## 仍须核实", "", *["- " + w for w in r["warnings"]]])
    return "\n".join(rows) + "\n"


def module_hashes(m):
    extra = core.EXTENSIONS & {g["kind"] for g in m["goals"].values()}
    return {name: hashlib.sha256((HERE/(name+".py")).read_bytes()).hexdigest()
            for name in sorted({"pdr_check", "proof_base", "spec_only", "symbolic"} | extra)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--goal", required=True)
    parser.add_argument("--ms", type=int, default=30000)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="为新结果指定尚不存在的目录")
    mode.add_argument("--verify", type=Path, help="仅重新验证此前 analysis.json 中的证据")
    args = parser.parse_args()
    core.require(0 < args.ms <= 2_000_000_000, "毫秒预算无效")
    if args.out:
        core.require(not args.out.exists(), "输出目录已存在，另选路径")
    m, digest = read(args.model)
    evidence = None
    if args.verify:
        saved, _ = read(args.verify)
        core.require(saved["format"] == "pdr-safety-1" and saved["model_sha256"] == digest
                     and saved["goal"] == args.goal and isinstance(saved["evidence"], dict),
                     "原模型字节、目标或证据格式不符")
        evidence = saved["evidence"]
    result = analyze(m, args.goal, args.ms, evidence)
    result["model_sha256"] = digest
    result["modules"] = module_hashes(m)
    content = report(m, result)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
        (args.out / "report.md").write_text(content, encoding="utf8")
    print(content if args.verify else content.splitlines()[0] + f"（{result['stats']['elapsed_ms']} ms）")
    if not args.verify and result["status"] == "unknown":
        print(result["reason"])
    if not args.verify and result["status"] == "counterexample":
        print("首处违反", "、".join(result["verification"]["violated"]))
    return {"proved": 0, "counterexample": 1, "unknown": 3, "conditional": 3}[result["status"]]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, ValueError, OSError, IndexError, RecursionError, z.Z3Exception) as exc:
        print("输入或范围错误", exc, file=sys.stderr)
        sys.exit(2)
