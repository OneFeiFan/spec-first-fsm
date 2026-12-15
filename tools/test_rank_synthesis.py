"""Small synthetic relations with direct arithmetic checks of the returned rows."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "spec-first-fsm" / "scripts"))
import z3 as z
from proof_base import Budget
from rank_synthesis import synthesize
from symbolic import language


class RankTests(unittest.TestCase):
    def solve(self, dom, relation, *, rounds=48, ms=5000):
        _, lit, var, domain, _ = language(z)
        lit("unrelated")
        x, y = var("x", dom), var("y", dom)
        edge = z.And(domain(x, dom), domain(y, dom), relation(x, y, lit))
        budget = Budget(ms)
        rank, stats = synthesize(dom, x, y, edge, budget, lit=lit, rounds=rounds)
        self.assertLessEqual(stats["rounds"], rounds)
        if rank is None:
            self.assertTrue(stats["reason"])
        else:
            self.assertEqual(stats["status"], "candidate")
            self.assertEqual(set(rank), set(dom))
            for k, row in rank.items():
                self.assertEqual(len(row), len(dom[k]))
                self.assertEqual(min(row), 0)
                self.assertTrue(all(type(c) is int and c <= 10**12 for c in row))
        return rank, stats

    def test_decreasing_counter(self):
        values = list(range(8, -9, -1))
        rank, stats = self.solve({"n": values}, lambda x, y, _: y["n"] == x["n"] - 1, rounds=2)
        self.assertEqual(stats["linear_fields"], ["n"])
        self.assertTrue(all(a > b for a, b in zip(rank["n"], rank["n"][1:])))

    def test_handoff(self):
        # Count up, then reset the counter on a change of phase.
        dom = {"phase": ["done", "start"], "n": list(range(-5, 5)), "flag": [True, False]}

        def relation(x, y, lit):
            return z.Or(
                z.And(x["phase"] == y["phase"], x["flag"] == y["flag"], y["n"] == x["n"] + 1),
                z.And(x["phase"] == lit("start"), y["phase"] == lit("done"),
                      x["flag"] == y["flag"], x["n"] == 4, y["n"] == -5),
                z.And(x["phase"] == y["phase"], x["n"] == y["n"], x["flag"], z.Not(y["flag"])))

        rank, _ = self.solve(dom, relation)
        self.assertTrue(all(a > b for a, b in zip(rank["n"], rank["n"][1:])))
        self.assertGreater(rank["phase"][1] + rank["n"][-1], rank["phase"][0] + rank["n"][0])
        self.assertGreater(rank["flag"][0], rank["flag"][1])

    def test_nonmonotone_order(self):
        rank, _ = self.solve({"n": [2, 0, 1]}, lambda x, y, _: z.Or(
            z.And(x["n"] == 2, y["n"] == 0), z.And(x["n"] == 0, y["n"] == 1)))
        self.assertGreater(rank["n"][0], rank["n"][1])
        self.assertGreater(rank["n"][1], rank["n"][2])

    def test_acyclic_but_not_additive(self):
        dom = {"a": [False, True], "b": [False, True]}
        rank, stats = self.solve(dom, lambda x, y, _: z.And(
            x["a"] == y["a"], x["b"] == x["a"], y["b"] != x["b"]))
        self.assertIsNone(rank)
        self.assertEqual(stats["status"], "template_unsat")

    def test_stutter(self):
        rank, stats = self.solve({"n": [1]}, lambda x, y, _: x["n"] == y["n"])
        self.assertIsNone(rank)
        self.assertEqual(stats["status"], "template_unsat")

    def test_no_edges(self):
        rank, stats = self.solve({"n": [1], "mode": ["ready"]}, lambda *_: False)
        self.assertEqual(rank, {"n": [0], "mode": [0]})
        self.assertEqual(stats["samples"], 0)

    def test_round_limit(self):
        rank, stats = self.solve({"n": [1, 2]}, lambda x, y, _: x["n"] > y["n"], rounds=1)
        self.assertIsNone(rank)
        self.assertEqual(stats["status"], "round_limit")

    def test_budget(self):
        rank, stats = self.solve({"n": [1]}, lambda *_: False, ms=0)
        self.assertIsNone(rank)
        self.assertEqual(stats["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
