"""Discover linear place invariants, audit independent claims, optionally search reachable branches."""
from collections import deque
from fractions import Fraction
from itertools import combinations
from math import gcd, lcm
from pathlib import Path
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import count_network as network
from contrast import read, sha
from spec_only import digest, keys, label, require


class Budget(network.Budget):
    def tick(self, count=1):
        self.steps += count - 1
        super().tick()


def limited(x):
    if x.bit_length() > 4096:
        raise network.Incomplete("精确计算的整数超过 4096 位二进制预算")
    return x


def primitive(v):
    """Clear denominators and common factors. The first nonzero coefficient is positive."""
    scale = 1
    for x in v:
        scale = limited(lcm(scale, x.denominator))
    xs = [limited(int(x * scale)) for x in v]
    unit = gcd(*xs)
    if next(x for x in xs if x) < 0:
        unit = -unit
    return tuple(x // unit for x in xs)


def kernel(rows, n, b):
    """A basis over Q, represented by primitive integer vectors, not a lattice basis."""
    b.tick(len(rows) * n + 1)
    a = [list(map(Fraction, row)) for row in rows]
    pivots = []
    for j in range(n):
        r = len(pivots)
        b.tick(len(a) + 1)
        p = next((i for i in range(r, len(a)) if a[i][j]), None)
        if p is None:
            continue
        a[p], a[r] = a[r], a[p]
        pivot = a[r][j]
        a[r] = [v / pivot for v in a[r]]
        for i, row in enumerate(a):
            if i == r or not row[j]:
                continue
            b.tick(n)
            a[i] = [x - row[j] * y for x, y in zip(row, a[r])]
            for x in a[i]:
                limited(x.numerator)
                limited(x.denominator)
        pivots.append(j)
    b.tick(n * (n - len(pivots)) + 1)
    basis = []
    for j in range(n):
        if j in pivots:
            continue
        x = [0] * n
        x[j] = 1
        for i, k in enumerate(pivots):
            x[k] = -a[i][j]
        basis.append(primitive(x))
    return basis


def rays(basis, n, b):
    """Extreme rays of the nonnegative part of the kernel. May be combinatorial."""
    q = len(basis)
    if not q:
        return []
    cols = list(zip(*basis))
    found = set()
    # A minimal nonnegative support leaves exactly one dimension after fixing its
    # zero coordinates. Some q-1 independent zero constraints suffice to find it.
    for zeros in combinations(range(n), q - 1):
        line = kernel([cols[i] for i in zeros], q, b)
        if len(line) != 1:
            continue
        b.tick(n * q)
        direction = primitive([sum(x * c for x, c in zip(col, line[0])) for col in cols])
        if min(direction) >= 0:
            found.add(direction)
    return sorted(found)


def product(x, y):
    return limited(sum(a * v for a, v in zip(x, y)))


def as_map(fields, vec):
    return {f: x for f, x in zip(fields, vec) if x}


def certificate(fields, starts, rows, vec, b):
    b.tick((len(starts) + len(rows)) * len(fields))
    require(all(product(vec, row) == 0 for row in rows), "守恒候选未通过逐分支复核")
    return dict(weights=as_map(fields, vec), nonnegative=min(vec) >= 0,
                initial=[product(vec, st) for st in starts])


def vector(fields, obj, *, signed=False):
    require(isinstance(obj, dict) and set(obj) <= set(fields), "位置名称超出模型")
    require(all(type(x) is int and (signed or x >= 0) for x in obj.values()), "数量或权重应为整数，消耗和产出不能为负")
    return tuple(limited(obj.get(f, 0)) for f in fields)


def petri(m, b):
    keys(m, "kind name places starts transitions")
    require(m["kind"] == "petri-1" and label(m["name"]), "只支持 petri-1 普通加权网")
    fields = m["places"]
    require(isinstance(fields, list) and fields and all(label(x) and x.isidentifier() for x in fields)
            and len(set(fields)) == len(fields), "位置需要互异的标识符")
    require(isinstance(m["starts"], list) and m["starts"], "没有初始标记")
    require(isinstance(m["transitions"], dict) and m["transitions"], "没有转移")
    b.tick((len(m["starts"]) + len(m["transitions"])) * len(fields))
    starts = []
    for st in m["starts"]:
        require(isinstance(st, dict) and set(st) == set(fields), "请列出起点每一项，含零值")
        starts.append(vector(fields, st))
    moves = []
    for a, tr in m["transitions"].items():
        require(label(a), "缺少转移名称")
        keys(tr, "consume produce")
        consume = vector(fields, tr["consume"])
        produce = vector(fields, tr["produce"])
        delta = tuple(y - x for x, y in zip(consume, produce))
        # Net change alone cannot encode a self-loop's minimum input.
        moves.append((a, 0, delta, lambda st, v=consume: all(x >= y for x, y in zip(st, v))))
    return fields, starts, moves, None


def counts(m, b, report):
    """Use the original count-network guards and atomically apply the original writes."""
    keys(m, "name groups starts visible definitions safety goal actions")
    # The count engine rejects the first nonconserving write. Localize *all* such
    # branches in the raw input for repair without pretending to execute that model.
    groups = {k: row["places"] for k, row in m["groups"].items()}
    n = sum(map(len, groups.values()))
    b.tick(n * len(m["starts"]) + 1)
    broken = []
    for a, action in m["actions"].items():
        for j, branch in enumerate(action["branches"]):
            b.tick(n + 1)
            d = branch["delta"]
            require(isinstance(d, dict) and all(type(x) is int for x in d.values()), "写入需要整数增减量")
            changes = {k: sum(d.get(f, 0) for f in places) for k, places in groups.items()}
            if any(changes.values()):
                broken.append(dict(action=a, branch=j, group_changes={k: v for k, v in changes.items() if v}))
    if broken:
        report["invalid_writes"] = broken
        raise ValueError("原始写入破坏计数分组前提，查看 invalid_writes。未推断可达性")
    fields, sizes, _, _, actions, _ = network.rules(m, b, with_scope=False)
    starts = [vector(fields, st) for st in m["starts"]]
    moves = []
    for a, (_, branches) in actions.items():
        for j, (guard, d) in enumerate(branches):
            moves.append((a, j, vector(fields, d, signed=True),
                          lambda st, ok=guard: ok(dict(zip(fields, st)))))
    return fields, starts, moves, tuple(sizes[f] for f in fields)


def audit(expect, fields, starts, rows, report, b):
    """A mismatch is a property of raw writes, even when no state enables them."""
    if expect is None:
        return
    require(isinstance(expect, dict) and expect, "独立预期不能为空")
    for name, claim in expect.items():
        keys(claim, "source weights", "total")
        src = claim["source"]
        keys(src, "kind text")
        require(label(name) and src["kind"] in ("demo", "contract", "user", "proposal") and label(src["text"]),
                "每条预期都要列出独立出处和原话")
        b.tick((len(starts) + len(rows)) * len(fields))
        weights = vector(fields, claim["weights"], signed=True)
        require(any(weights), "不能用全零权重声称守恒")
        initial = [product(weights, st) for st in starts]
        wrong = []
        if "total" in claim:
            require(type(claim["total"]) is int, "起始总量应为整数")
            wrong = [i for i, v in enumerate(initial) if v != claim["total"]]
        for row, column in zip(rows, report["columns"]):
            delta = product(weights, row)
            if delta:
                column["changes"][name] = delta
        report["claims"][name] = dict(claim, initial=initial, wrong_starts=wrong)


def explore(fields, starts, moves, limits, report, b, cap):
    """BFS from all starts. Safety checks, if present, never prune the graph."""
    result = report["reachability"]
    result.update(status="unknown", states=0)
    queue, via = deque(), {}

    def discover(st, parent):
        if st in via:
            return
        if len(via) >= cap:
            raise network.Incomplete("可达标记超过 --states 预算")
        via[st] = parent
        queue.append(st)
        result["states"] = len(via)

    def witness(st, step, nxt):
        before = st
        steps = [step]
        while via[st][0] is not None:
            b.tick()
            st, action = via[st]
            steps.append(action)
        return dict(start=via[st][1], steps=steps[::-1],
                    before=dict(zip(fields, before)), after=dict(zip(fields, nxt)))

    for i, st in enumerate(starts):
        discover(st, (None, i))
    while queue:
        st = queue.popleft()
        for (a, j, d, enabled), column in zip(moves, report["columns"]):
            b.tick(len(fields))
            if not enabled(st):
                continue
            nxt = tuple(limited(x + y) for x, y in zip(st, d))
            if limits and any(not 0 <= x <= n for x, n in zip(nxt, limits)):
                # A previous valid firing of this branch can coexist with this bad attempt.
                rejected = witness(st, [a, j], nxt)
                rejected.update(completed=False, guard_enabled=True,
                                out_of_bounds={f: x for f, x, n in zip(fields, nxt, limits) if not 0 <= x <= n})
                result.update(status="invalid", invalid_write=rejected)
                if column["enabled"] == "unknown":
                    column["enabled"] = "guard_reachable"
                raise ValueError("允许的计数写入越界，见 reachability.invalid_write")
            if column["enabled"] == "unknown":
                if column["changes"]:
                    column["witness"] = witness(st, [a, j], nxt)
                column["enabled"] = "reachable"
            discover(nxt, (st, [a, j]))
    b.tick()
    for column in report["columns"]:
        if column["enabled"] == "unknown":
            column["enabled"] = "unreachable"
    result["status"] = "complete"


def engine_hashes():
    return {f: sha(Path(__file__).with_name(f)) for f in
            ("place_invariants.py", "count_network.py", "spec_only.py", "contrast.py")}


def analyze(model, expect=None, *, reach=False, find_rays=False,
            ms=15000, work=2000000, states=10000):
    try:
        b = Budget(ms, work)
    except OverflowError as exc:
        raise ValueError("时间预算过大") from exc
    r = dict(format="places-1", status="unknown", complete=False, frozen=False, adopted=False,
             requested=dict(reach=reach, rays=find_rays, ms=ms, work=work, states=states),
             claims={}, reachability=dict(status="not_checked"), engine=engine_hashes())
    try:
        require(ms > 0 and work > 0 and states > 0, "预算必须为正")
        require(isinstance(model, dict), "必须提供独立的网模型")
        r.update(model=digest(model), expect=None if expect is None else digest(expect))
        if "kind" in model:
            r["input"] = "petri-1"
            fields, starts, moves, limits = petri(model, b)
        else:
            r["input"] = "count_network"
            fields, starts, moves, limits = counts(model, b, r)
        rows = [d for _, _, d, _ in moves]
        r["places"] = fields
        r["columns"] = [dict(action=a, branch=j, delta=as_map(fields, d), changes={}, enabled="unknown")
                        for a, j, d, _ in moves]
        audit(expect, fields, starts, rows, r, b)
        r["audit"] = ("no_claims" if not r["claims"] else
                      "mismatch" if any(x["wrong_starts"] for x in r["claims"].values())
                      or any(x["changes"] for x in r["columns"]) else "preserved")
        basis = kernel(rows, len(fields), b)
        r["basis"] = [certificate(fields, starts, rows, v, b) for v in basis]
        r["rank"] = len(fields) - len(basis)
        if reach:
            explore(fields, starts, moves, limits, r, b, states)
        if find_rays:
            r["rays"] = [certificate(fields, starts, rows, v, b) for v in rays(basis, len(fields), b)]
        b.tick()
        r.update(status="discrepancy" if r["audit"] == "mismatch" else "analyzed", complete=True)
    except (network.Incomplete, RecursionError) as exc:
        r.update(status="unknown", reason=str(exc))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        r.update(status="invalid", reason=str(exc))
    r["stats"] = b.stats()
    r["seal"] = digest(r)
    return r


def path_text(w):
    steps = [f"{a}[{j}]" for a, j in w["steps"]]
    return " → ".join(steps if len(steps) <= 8 else steps[:4] + ["…"] + steps[-3:])


def brief_changes(r):
    # Show the first concrete discrepancy before branches that may never run.
    rows = [col for col in r["columns"] if col["changes"]]
    starts = [(k, i) for k, c in r["claims"].items() for i in c["wrong_starts"]]
    lines = [f"有 {len(starts)} 处起点差异，{len(rows)} 个原始分支的写法与约定总量不符。"]
    if starts:
        key, i = starts[0]
        c = r["claims"][key]
        lines.append(f"{key} 在起点 {i} 应为 {c['total']}，实为 {c['initial'][i]}。")
    if rows:
        def priority(col):
            return (("guard_reachable", "reachable", "unknown", "unreachable").index(col["enabled"]),
                    len(col.get("witness", {}).get("steps", [])))
        col = min(rows, key=priority)
        resource, delta = next(iter(col["changes"].items()))
        label = f"{col['action']}（分支 {col['branch']}）"
        diff = f"{'多' if delta > 0 else '少'} {abs(delta)}"
        if "witness" in col:
            w = col["witness"]
            lines.append(f"从起点 {w['start']} 经 {len(w['steps'])} 步可发生。{label}使{resource}{diff}。")
            lines.append(path_text(w))
        elif col["enabled"] == "guard_reachable":
            lines.append(f"按{label}的原始增减量，{resource}会{diff}。本次写入未成功。")
        else:
            note = ("从所有起点都走不到该分支。" if col["enabled"] == "unreachable"
                    else "当前还不能确认能否走到。")
            lines.append(f"若执行{label}，{resource}会{diff}。{note}")
    return lines


def scene(r):
    lines = ["# 哪些数量在交接时应保持不变", ""]
    if not r["complete"]:
        lines.append(("未算完。" if r["status"] == "unknown" else "输入不能按此模型解释。") + r["reason"])
        lines.append("以下仅保留已查到的证据，不作整体结论。")
    invalid = r["reachability"].get("invalid_write")
    if invalid:
        action, branch = invalid["steps"][-1]
        bad = "、".join(f"{f}={v}" for f, v in invalid["out_of_bounds"].items())
        lines.append(f"从起点 {invalid['start']} 走到{action}（分支 {branch}）时守卫成立，"
                     f"但写入越界（{bad}）。最后一步未执行。")
        lines.append(path_text(invalid))
    if "audit" in r:
        if r["audit"] == "no_claims":
            lines.append("没有独立的业务预期。找到的等式只描述给定写法。")
        elif r["audit"] == "preserved":
            lines.append("起点与每个原始分支都符合列出的守恒要求。")
        else:
            lines += brief_changes(r)
        if any(c["source"]["kind"] in ("proposal", "demo") for c in r["claims"].values()):
            lines.append("有预期来自提议或演练，不代表业务已经批准。")
    if "basis" in r:
        lines += ["", f"有理数零空间有 {len(r['basis'])} 个基向量。以下最多列出 4 条，优先显示非负最小支撑。", ""]
        if "rays" in r:
            lines.append(f"非负最小支撑共有 {len(r['rays'])} 条。")
        for row in r.get("rays", r["basis"])[:4]:
            weights = row["weights"]
            if len(weights) > 8:
                terms = f"含 {len(weights)} 个非零项，权重见记录"
            else:
                terms = " + ".join(f"{v}×{k}" if v != 1 else k for k, v in weights.items())
            initial = row["initial"]
            count = str(initial[0]) if len(set(initial)) == 1 else f"随起点变化（{len(initial)} 个起点）"
            lines.append(f"- {terms.replace(' + -', ' - ')}，起点总量{count}。")
    lines += ["", "完整权重、分支编号和可达性范围见 invariants.json。仅核对数量，不保证身份、时限或最终完成。", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("--expect", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--reach", action="store_true")
    ap.add_argument("--rays", action="store_true")
    ap.add_argument("--ms", type=int, default=15000)
    ap.add_argument("--work", type=int, default=2000000)
    ap.add_argument("--states", type=int, default=10000)
    a = ap.parse_args()
    try:
        expected = read(a.expect) if a.expect else None
        require(not a.expect or expected is not None, "--expect 不能为 null")
        result = analyze(read(a.model), expected, reach=a.reach, find_rays=a.rays,
                         ms=a.ms, work=a.work, states=a.states)
        a.out.mkdir(exist_ok=False, parents=True)
        (a.out / "invariants.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        (a.out / "scene.md").write_text(scene(result), encoding="utf8")
        print(result["status"], result.get("audit", ""), result["reachability"]["status"], result["stats"])
        return {"analyzed": 0, "discrepancy": 1, "invalid": 2, "unknown": 3}[result["status"]]
    except (OSError, ValueError, RecursionError) as exc:
        print("读取或写入失败", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
