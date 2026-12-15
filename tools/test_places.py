"""Small independent checks for place_invariants. No solver, deployment or external project."""
from itertools import product
from math import gcd
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "spec-first-fsm"
sys.path.insert(0, str(SKILL / "scripts"))
from place_invariants import analyze, read, digest, scene, engine_hashes, network

ASSETS = SKILL / "assets" / "places"
EXISTING = None


def claim(weights, total=None):
    item = dict(source=dict(kind="demo", text="独立的示例约束"), weights=weights)
    if total is not None:
        item["total"] = total
    return {"资源": item}


def tiny():
    return {
        "kind": "petri-1", "name": "两张卡分别可用或已用", "places": ["空闲", "使用"],
        "starts": [{"空闲": 2, "使用": 0}],
        "transitions": {"启用": {"consume": {"空闲": 1}, "produce": {"使用": 1}}}
    }


def count_model():
    return {
        "name": "人员与座位各自守恒。检查就座时人和名额能否一一对上。",
        "groups": {"人员": {"total": 2, "places": ["等待", "已入"]},
                   "座位": {"total": 2, "places": ["空位", "占用"]}},
        "starts": [{"等待": 2, "已入": 0, "空位": 2, "占用": 0}],
        "visible": ["已入"], "definitions": {"候场": ["gt", "$等待", 0]},
        "safety": {"登记一致": ["eq", "$已入", "$占用"]},
        "goal": ["eq", "$已入", 2],
        "actions": {"进场": {"duration": 1, "branches": [
            {"if": ["and", "?候场", ["gt", "$空位", 0]], "delta": {"等待": -1, "已入": 1, "空位": -1, "占用": 1}},
            {"if": ["eq", "$等待", 1], "delta": {"等待": -1, "已入": 1}},
            {"if": ["eq", "$空位", 3], "delta": {"空位": -1, "占用": 1}}
        ]}}
    }


def check_record(r, m, expected):
    if digest({k: v for k, v in r.items() if k != "seal"}) != r.get("seal"):
        raise ValueError("结果已修改")
    if (r.get("model"), r.get("expect")) != (digest(m), digest(expected)):
        raise ValueError("示例或预期已变化")
    if r.get("format") != "places-1" or r.get("complete") is not True:
        raise ValueError("格式不符或报告未完成")
    if r.get("engine") != engine_hashes():
        raise ValueError("脚本或依赖摘要缺失或过期，旧记录仅供历史查阅")
    options = dict(reach=True, rays=True, work=2000000, ms=15000, states=10000)
    if digest(r.get("requested")) != digest(options):
        raise ValueError("计算选项缺失或不同，旧记录仅供历史查阅")


def archive(name):
    m = read(ASSETS / (name + ".json"))
    expected = read(ASSETS / "archive.claims.json")
    if not EXISTING:
        return m, expected, analyze(m, expected, reach=True, find_rays=True)
    r = read(EXISTING / name / "invariants.json")
    check_record(r, m, expected)
    return m, expected, r


def archive_states(m):
    # Independent batch-specific dynamics, in lifecycle order. No guard compiler or incidence matrix.
    n = m["transitions"]["阅览室开箱"]["produce"]["阅览室原卷"]
    states = {(4, 2, 0, 0, 0, 0, 0)}
    while True:
        before = len(states)
        for originals, boxes, ready, transit, delivered, room, back in list(states):
            if originals >= 2 and boxes:
                states.add((originals - 2, boxes - 1, ready + 1, transit, delivered, room, back))
            if ready:
                states.add((originals, boxes, ready - 1, transit + 1, delivered, room, back))
            if transit:
                states.add((originals, boxes, ready, transit - 1, delivered + 1, room, back))
            if delivered:
                states.add((originals, boxes, ready, transit, delivered - 1, room + n, back + 1))
            if back:
                states.add((originals, boxes + 1, ready, transit, delivered, room, back - 1))
        if before == len(states):
            return states


class Places(unittest.TestCase):
    def test_archive(self):
        for name, broken in [("archive", False), ("archive-loss", True)]:
            m, expected, r = archive(name)
            states = archive_states(m)
            self.assertEqual(r["reachability"], dict(status="complete", states=len(states)))
            self.assertEqual(len(states), 21)
            self.assertEqual((r["rank"], len(r["basis"]), len(r["rays"])), (5, 2, 2))
            self.assertTrue(any(not x["nonnegative"] for x in r["basis"]))
            self.assertEqual(any(a + 2 * (c + d + e) + f != 4 for a, _, c, d, e, f, _ in states), broken)
            self.assertTrue(all(b + c + d + e + g == 2 for _, b, c, d, e, _, g in states))
            self.assertIn(expected["周转箱"]["weights"], [x["weights"] for x in r["rays"]])
            new_weight = {**expected["原卷"]["weights"], "阅览室原卷": 2 if broken else 1}
            self.assertIn(new_weight, [x["weights"] for x in r["rays"]])
            self.assertEqual(r["audit"], "mismatch" if broken else "preserved")
            changes = [x for x in r["columns"] if x["changes"]]
            if not broken:
                self.assertFalse(changes)
                continue
            self.assertEqual(len(changes), 1)
            self.assertEqual(changes[0]["changes"], {"原卷": -1})
            w = changes[0]["witness"]
            self.assertEqual(w["steps"], [[a, 0] for a in ("库房封装", "运输交接", "前台签收", "阅览室开箱")])
            st = m["starts"][w["start"]].copy()
            for i, (action, _) in enumerate(w["steps"]):
                if i == 3:
                    self.assertEqual(st, w["before"])
                tr = m["transitions"][action]
                for f, x in tr["consume"].items():
                    self.assertGreaterEqual(st[f], x)
                    st[f] -= x
                for f, x in tr["produce"].items():
                    st[f] += x
            self.assertEqual(st, w["after"])

    def test_small_rays(self):
        # Entries in {-1,0,1}, 3 columns. Primitive minimal supports have weights <= 2
        # (the largest absolute 2-by-2 minor). Brute-force separately from RREF.
        for rows, rank in [([(0, 0, 0)], 0), ([(1, -1, -1)], 1),
                           ([(1, 1, 1)], 1), ([(1, 1, -1), (1, -1, 0)], 2),
                           ([(1, -1, 0), (0, 1, -1), (1, 1, -1)], 3)]:
            fields = list("abc")
            transitions = {str(i): {"consume": {k: -x for k, x in zip(fields, row) if x < 0},
                                    "produce": {k: x for k, x in zip(fields, row) if x > 0}}
                           for i, row in enumerate(rows)}
            m = dict(kind="petri-1", name="小整数网", places=fields,
                     starts=[dict.fromkeys(fields, 0)], transitions=transitions)
            r = analyze(m, find_rays=True)
            self.assertEqual(r["audit"], "no_claims")
            self.assertEqual((r["rank"], len(r["basis"])), (rank, 3 - rank))
            pool = {v: {i for i, c in enumerate(v) if c} for v in product(range(3), repeat=3)
                    if gcd(*v) == 1 and all(sum(x * y for x, y in zip(row, v)) == 0 for row in rows)}
            oracle = {v for v, s in pool.items() if not any(t < s for t in pool.values())}
            self.assertEqual({tuple(x["weights"].get(f, 0) for f in fields) for x in r["rays"]}, oracle)

    def test_exact_ratios(self):
        m = tiny()
        m["transitions"]["启用"] = {"consume": {"空闲": 2}, "produce": {"使用": 3}}
        r = analyze(m, find_rays=True)
        self.assertEqual(r["rays"], [dict(weights={"空闲": 3, "使用": 2}, initial=[6], nonnegative=True)])

    def test_unreachable_raw_write_and_identity(self):
        m = tiny()
        # Net delta +1, but the read arc still requires three used cards.
        m["transitions"]["增发"] = {"consume": {"使用": 3}, "produce": {"使用": 4}}
        expected = claim({"空闲": 1, "使用": 1}, 2)
        r = analyze(m, expected)
        self.assertEqual(r["status"], "discrepancy")
        self.assertEqual(r["columns"][1]["enabled"], "unknown")
        r = analyze(m, expected, reach=True)
        self.assertEqual(r["columns"][1]["changes"], {"资源": 1})
        self.assertEqual(r["columns"][1]["enabled"], "unreachable")
        self.assertNotIn("witness", r["columns"][1])
        # Whether the same person used two cards is absent from these counts.
        self.assertEqual(r["reachability"]["states"], 3)
        self.assertFalse(r["frozen"] or r["adopted"])

    def test_starts_and_unbounded(self):
        m = tiny()
        m["starts"].append({"空闲": 0, "使用": 1})
        r = analyze(m, claim({"空闲": 1, "使用": 1}, 2))
        self.assertEqual(r["claims"]["资源"]["wrong_starts"], [1])
        self.assertEqual(r["basis"][0]["initial"], [2, 1])
        m["transitions"]["增发"] = {"consume": {}, "produce": {"使用": 1}}
        r = analyze(m, claim({"空闲": 1, "使用": 1}), reach=True, states=4)
        self.assertEqual(r["status"], "unknown")
        self.assertFalse(r["complete"])
        self.assertEqual(r["columns"][-1]["enabled"], "reachable")
        self.assertEqual(r["reachability"]["status"], "unknown")
        r = analyze(tiny(), work=1)
        self.assertEqual(r["status"], "unknown")
        self.assertFalse(r["complete"])

    def test_count_adapter(self):
        m = count_model()
        r = analyze(m, claim({"已入": 1, "占用": -1}, 0), reach=True)
        self.assertEqual(r["audit"], "mismatch")
        self.assertEqual(r["reachability"], {"status": "complete", "states": 4})
        self.assertEqual([x["enabled"] for x in r["columns"]], ["reachable", "reachable", "unreachable"])
        self.assertEqual(r["columns"][1]["witness"]["steps"], [["进场", 0], ["进场", 1]])
        self.assertEqual(r["columns"][2]["changes"], {"资源": -1})
        # Use the existing model as-is, not a second run of its prior business checks.
        existing = read(ASSETS.parent / "networks" / "small.model.json")
        r = analyze(existing, find_rays=True)
        self.assertEqual({tuple(sorted(x["weights"])) for x in r["rays"]},
                         {tuple(sorted(g["places"])) for g in existing["groups"].values()})
        self.assertEqual(r["reachability"]["status"], "not_checked")

    def test_count_invalid(self):
        m = count_model()
        m["actions"]["进场"]["branches"][1]["delta"]["已入"] = 2
        r = analyze(m, reach=True)
        self.assertEqual(r["invalid_writes"], [dict(action="进场", branch=1, group_changes={"人员": 1})])
        self.assertEqual(r["status"], "invalid")
        self.assertEqual(r["reachability"]["status"], "not_checked")
        m = count_model()
        m["actions"]["进场"]["branches"][2]["if"] = True
        r = analyze(m, reach=True)
        self.assertEqual(r["status"], "invalid")
        self.assertEqual(r["reachability"]["invalid_write"]["after"]["空位"], -1)

    def test_guard_reachable_without_valid_write(self):
        m = count_model()
        m["actions"]["进场"]["branches"][2]["if"] = ["eq", "$空位", 0]
        r = analyze(m, claim({"已入": 1, "占用": -1}, 0), reach=True)
        col = r["columns"][2]
        self.assertEqual(r["status"], "invalid")
        self.assertEqual(col["enabled"], "guard_reachable")
        self.assertNotIn("witness", col)
        rejected = r["reachability"]["invalid_write"]
        self.assertTrue(rejected["guard_enabled"])
        self.assertFalse(rejected["completed"])
        self.assertEqual(rejected["out_of_bounds"], {"空位": -1, "占用": 3})
        self.assertEqual(rejected["steps"], [["进场", 0], ["进场", 0], ["进场", 2]])
        display = scene(r)
        self.assertIn("守卫成立", display)
        self.assertIn("最后一步未执行", display)
        self.assertIn("进场[0] → 进场[0] → 进场[2]", display)
        self.assertNotIn("还不能确认", display)
        # One branch can work at the start yet overflow from a different marking.
        m["actions"]["进场"]["branches"][2]["if"] = True
        r = analyze(m, claim({"已入": 1, "占用": -1}, 0), reach=True)
        self.assertEqual(r["columns"][2]["enabled"], "reachable")
        self.assertEqual(r["columns"][2]["witness"]["steps"], [["进场", 2]])
        self.assertIn("最后一步未执行", scene(r))

    def test_count_scope_optional(self):
        m = count_model()
        self.assertEqual(network.rules(m, network.Budget(1000, 5000))[-1],
                         dict(count_domain="9", labelled_bits=5, labelled_domain="16"))
        with patch.object(network.math, "comb", side_effect=AssertionError("不应计算组合数")):
            self.assertIsNone(network.rules(m, network.Budget(1000, 5000), with_scope=False)[-1])
            r = analyze(m)
            self.assertEqual(r["status"], "analyzed")

    def test_existing_guards(self):
        m = tiny()
        expected = claim({"空闲": 1, "使用": 1}, 2)
        r = analyze(m, expected, reach=True, find_rays=True)
        check_record(r, m, expected)
        for key, changed in (("engine", None), ("engine", dict(r["engine"], **{"count_network.py": "old"})),
                             ("requested", None), ("requested", dict(r["requested"], work=7)),
                             ("requested", dict(r["requested"], reach=1))):
            stale = {k: v for k, v in r.items() if k not in ("seal", key)}
            if changed is not None:
                stale[key] = changed
            stale["seal"] = digest(stale)
            with self.assertRaisesRegex(ValueError, "历史查阅"):
                check_record(stale, m, expected)

    def test_unsupported(self):
        for broken in [dict(kind="colored"), dict(places=["a", "a"]), dict(starts=[{"空闲": 1}])]:
            self.assertEqual(analyze({**tiny(), **broken})["status"], "invalid")
        m = tiny()
        m["transitions"]["启用"]["reset"] = ["空闲"]
        self.assertEqual(analyze(m)["status"], "invalid")
        for weights in ({"空闲": True}, {"空闲": 0}, {"缺项": 1}):
            self.assertEqual(analyze(tiny(), claim(weights))["status"], "invalid")

    def test_summary_and_traceability(self):
        m = tiny()
        m["starts"][0]["空闲"] = 9
        m["transitions"]["复核"] = {"consume": {"使用": 10}, "produce": {"使用": 11}}
        m["transitions"]["归还"] = {"consume": {"使用": 9}, "produce": {}}
        r = analyze(m, claim({"使用": 1, "空闲": 1}, 9), reach=True)
        self.assertEqual(set(r["engine"]), {"place_invariants.py", "spec_only.py", "count_network.py", "contrast.py"})
        self.assertEqual(digest({k: v for k, v in r.items() if k != "seal"}), r["seal"])
        display = scene(r)
        self.assertIn("经 10 步", display)
        self.assertIn("归还", display)
        self.assertNotIn("复核", display)
        self.assertIn("…", display)
        self.assertIn("演练", display)
        self.assertEqual(len(r["columns"][-1]["witness"]["steps"]), 10)


if __name__ == "__main__":
    if "--existing" in sys.argv:
        idx = sys.argv.index("--existing")
        EXISTING = Path(sys.argv.pop(idx + 1))
        sys.argv.pop(idx)
    unittest.main()
