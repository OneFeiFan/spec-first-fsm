"""Focused offline comparisons for pdr_check.py. No full-scale enumeration."""
from collections import deque
from copy import deepcopy
import argparse
import hashlib
import importlib.util
import itertools
import json
import math
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "spec-first-fsm"
if __name__ == "__main__" and importlib.util.find_spec("z3") is None:
    py = Path.home() / ".codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe"
    if not py.exists() or py.resolve() == Path(sys.executable).resolve():
        sys.exit("需要 z3-solver")
    sys.exit(subprocess.call([str(py), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(ROOT / "scripts"))
import pdr_check as pdr
import spec_only as core


def explicit(model, key):
    """Independent raw BFS oracle for small tests. No symbolic transition relation."""
    init, inv, actions, goals, _ = core.prepare(model)
    g, target, when = goals[key]
    n = math.prod(map(len, model["state"].values()))
    c = math.prod(map(len, model["context"].values()))
    work = sum(1 + math.prod(len(model["state"][k]) for k in r.get("writes", []))
               for rows in model["operations"].values() for r in rows)
    core.require(n <= 1500 and c <= 128 and n * c * work <= 1_000_000, "对照只用小域")
    states = core.universe(model["state"])
    queue = deque(s for s in states if init(s))
    seen = set()
    contexts = core.universe(model["context"])
    while queue:
        state = queue.popleft()
        value = core.canonical(state)
        if value in seen:
            continue
        seen.add(value)
        if not all(p(state) for p in inv.values()) or g["kind"] == "avoid" and target(state):
            return "counterexample", len(seen)
        for op, branches in actions.items():
            for u in contexts:
                [(r, post)] = [(r, post) for r, hit, post in branches if hit(state, u)]
                if r["decision"] != "allow":
                    continue
                writes = r["writes"]
                for combination in itertools.product(*(model["state"][k] for k in writes)):
                    nxt = {**state, **dict(zip(writes, combination))}
                    if not post(state, u, nxt):
                        continue
                    if g["kind"] == "forbid" and op in g["via"] and when(state, u) and target(nxt):
                        return "counterexample", len(seen)
                    queue.append(nxt)
    return "proved", len(seen)


def test(section="all"):
    log = {"crosscheck": [], "blocked": []}

    def check(m, goal, name, expected):
        oracle, visited = explicit(m, goal)
        result = pdr.analyze(m, goal, 10000)
        core.require(expected == result["status"] == oracle, f"{name} 不一致 {result}")
        log["crosscheck"].append(dict(name=name, states_visited=visited, status=oracle,
                                      ms=result["stats"]["elapsed_ms"]))
        return result

    def blocked(m, target, reason, cert=None, ms=10000):
        result = pdr.analyze(m, target, ms, cert)
        core.require(result["status"] == "unknown" and reason in result["reason"] and "evidence" not in result,
                     f"未拦截 {reason} {result}")
        if ms == 1:
            # Milliseconds are truncated. This only tests the initial budget check.
            core.require(result["stats"]["calls"] == 0, "首个求解调用之前应已耗尽时间")
        log["blocked"].append(reason)

    if section == "audit":
        audit(log, blocked)
        print(json.dumps(log, ensure_ascii=False, indent=2))
        return
    if section == "permissions":
        permissions(log, blocked)
        print(json.dumps(log, ensure_ascii=False, indent=2))
        return
    for filename, wanted in [("transfer", "proved"), ("transfer-gap", "counterexample")]:
        m, _ = pdr.read(ROOT / "assets" / "pdr" / (filename+".json"))
        for k in ("remainingA", "remainingB"):
            m["state"][k] = [0, 1, 2]
        result = check(m, "Exclusive", filename, wanted)
        if wanted == "proved":
            blocked(m, "Exclusive", "初态", {"exclude": [{}]})
            blocked(m, "Exclusive", "违规状态", {"exclude": []})
            # The goal alone is not inductive if the bench owner is unconstrained.
            blocked(m, "Exclusive", "不能保持归纳式", {"exclude": [{"A": "testing", "B": "testing"}]})
        else:
            wrong = deepcopy(result["evidence"])
            step = wrong["trace"]["steps"][0]
            step["after"]["remainingA"] = 0
            blocked(m, "Exclusive", "原始规则", wrong)

    good, _ = pdr.read(ROOT / "assets" / "approval-fixed.json")
    bad, _ = pdr.read(ROOT / "assets" / "approval-stale.json")
    check(good, "G3", "edge-safe", "proved")
    check(bad, "G3", "edge-failure", "counterexample")
    blocked(bad, "G1", "仅支持")

    hidden = deepcopy(bad)
    hidden["invariants"]["Ban"] = dict(test=["not", hidden["goals"]["G4"]["target"]], **{"from": ["S4"]})
    hit = check(hidden, "G4", "raw-post", "counterexample")
    core.require(set(hit["verification"]["violated"]) == {"G4", "Ban"}, "过滤前后继未保留")
    hidden["initial"]["test"] = ["or", hidden["initial"]["test"], ["eq", "$phase", "published"]]
    # The query changes to a forbidden publish edge. A filtered initial state
    # alone must not be reported as a violation of that edge.
    hit = check(hidden, "G3", "raw-start", "counterexample")
    core.require(hit["goal_result"] == "unknown" and hit["verification"]["steps"] == 0, "混淆不变量与目标")

    branch = deepcopy(good)
    branch["context"] = {"online": [False, True]}
    rule = branch["operations"]["approve"][0]
    rule["many"] = True
    rule["post"] = ["and", ["eq", "^phase", "approved"], ["implies", "@online", "^fresh"]]
    branch["goals"]["G3"]["when"] = ["and", ["not", "@online"], ["not", "$fresh"]]
    hit = check(branch, "G3", "nondeterministic-context", "counterexample")
    wrong = deepcopy(hit["evidence"])
    wrong["trace"]["steps"][-1]["context"]["online"] = 0
    blocked(branch, "G3", "取值", wrong)
    rule["many"] = False
    blocked(branch, "G3", "many")
    rule["post"] = False
    blocked(branch, "G3", "无域内后继")
    rule["post"] = ["and", ["eq", "^phase", "$phase"], ["iff", "^fresh", "$fresh"]]
    blocked(branch, "G3", "effect")
    permissions(log, blocked)
    audit(log, blocked)
    print(json.dumps(log, ensure_ascii=False, indent=2))


def permissions(log, blocked):
    good, _ = pdr.read(ROOT / "assets" / "approval-fixed.json")
    branch = deepcopy(good)
    rule = branch["operations"]["approve"][0]
    branch["operations"]["approve"][1]["decision"] = "open"
    blocked(branch, "G3", "尚未确定")
    branch["operations"]["approve"][1]["decision"] = "deny"
    rule["when"] = False
    blocked(branch, "G3", "未覆盖")
    rule["when"] = True
    blocked(branch, "G3", "重叠")
    branch["initial"]["test"] = False
    blocked(branch, "G3", "原始初态为空")
    good["sources"]["S4"]["assumed"] = True
    conditional = pdr.analyze(good, "G4", 10000)
    core.require(conditional["status"] == "conditional" and conditional["warnings"], "误把假设当批准")
    log["assumed"] = conditional["status"]


def audit(log, blocked):
    m, _ = pdr.read(ROOT / "assets" / "approval-fixed.json")
    for mode in ("state", "context", "work"):
        large = deepcopy(m)
        if mode == "work":
            large["state"]["tag"] = list(range(200))
            large["operations"]["approve"][0]["writes"].append("tag")
        else:
            large[mode]["tag"] = list(range(1600))
        with patch.object(core, "universe", side_effect=AssertionError("不能先生成笛卡尔积")):
            try:
                explicit(large, "G3")
            except ValueError as exc:
                core.require("小域" in str(exc), str(exc))
                log["blocked"].append("size_" + mode)
            else:
                raise AssertionError("应在枚举前停止")

    blocked(m, "G3", "时间预算", ms=1)
    first = deepcopy(m)
    first["operations"]["approve"][1]["decision"] = "open"
    first["initial"]["test"] = ["and", ["eq", "$phase", "draft"], "$fresh"]
    hit = pdr.analyze(first, "G3", 10000)
    core.require(hit["status"] == "counterexample" and hit["goal_result"] == "unknown"
                 and hit["verification"] == {"steps": 0, "violated": ["I1"]}
                 and hit["coverage"]["contract"] == "not_checked"
                 and "D1" in pdr.report(first, hit), "未保留初态违规或未决分支")
    replayed = pdr.analyze(first, "G3", 10000, hit["evidence"])
    core.require(replayed["verification"] == hit["verification"], "零步反例无法复核")
    fake = deepcopy(hit["evidence"])
    fake["trace"]["initial"]["fresh"] = False
    blocked(first, "G3", "起点", fake)
    fake["trace"]["steps"].append({})
    blocked(first, "G3", "尚未确定", fake)
    log["zero_step"] = hit["verification"]

    # Nonselected goal validation still runs the deadline extension.
    m["goals"]["Time"] = {"kind": "deadline", "from": ["S4"], "where": True, "target": True,
                          "unit": "步", "limit": 4, "control": [],
                          "durations": {k: [1, 1] for k in ("A1", "A2", "A3")}}
    m["sources"]["S4"]["requires"].append("deadline")
    impossible = ["and", ["eq", "$phase", "draft"], "$fresh"]
    log["coverage"] = []
    for when, target, expected, trigger, legal in [
        (impossible, True, "conditional", "excluded_by_certificate", "nonempty"),
        (["not", "$fresh"], impossible, "conditional", "possible_at_start", "empty"),
        (["eq", "$phase", "approved"], ["eq", "$phase", "draft"], "conditional", "not_established", "nonempty"),
        (["eq", "$phase", "draft"], True, "proved", "possible_at_start", "nonempty"),
    ]:
        m["goals"]["G3"].update(when=when, target=target)
        result = pdr.analyze(m, "G3", 10000)
        text = pdr.report(m, result)
        core.require(result["status"] == expected and result["coverage"]["trigger"] == trigger
                     and result["coverage"]["legal_target"] == legal
                     and all(word in text for word in ("可达", "版本", "when", "via", "target", m["scope"]["inside"]))
                     and ("Time" in result["skipped"]), f"触发可达性或披露不符 {result}")
        log["coverage"].append(result["coverage"])
    files = pdr.module_hashes(m)
    core.require(set(files).intersection(core.EXTENSIONS) == {"deadline"} and
                 files["deadline"] == hashlib.sha256((ROOT/"scripts/deadline.py").read_bytes()).hexdigest(),
                 "扩展模块摘要不匹配")
    log["extensions"] = sorted(set(files).intersection(core.EXTENSIONS))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=("all", "permissions", "audit"), default="all")
    test(cli.parse_args().case)
