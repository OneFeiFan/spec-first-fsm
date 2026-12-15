"""Check finite upset counts against direct enumeration of assignments."""
from itertools import combinations, product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'))
from premises import Budget, Limit
from upsets import Family


class Upsets(unittest.TestCase):
    def test_all_four_stage_orders(self):
        # Generate every strict order compatible with the numbering 0,1,2,3.
        pairs = list(combinations(range(4), 2))
        checked = 0
        for flags in product((False, True), repeat=len(pairs)):
            edges = {pair for pair, flag in zip(pairs, flags) if flag}
            if any((i, j) in edges and (j, k) in edges and (i, k) not in edges
                   for i, j, k in combinations(range(4), 3)):
                continue
            checked += 1
            up = [(1 << i) + sum(1 << j for a, j in edges if i == a) for i in range(4)]
            family = Family(up, Budget())
            for free in range(15, -1, -1):
                stages = [i for i in reversed(range(4)) if free & (1 << i)]
                worlds = [dict(zip(stages, answers))
                          for answers in product((False, True), repeat=len(stages))]
                valid = [w for w in worlds if all(w[i] <= w[j] for i, j in edges
                                                  if i in w and j in w)]
                self.assertEqual(family.count(free), len(valid), (up, free))
                worst = {}
                for i in stages:
                    yes = sum(w[i] for w in valid)
                    expected = yes, len(valid) - yes
                    self.assertEqual(family.split(free, i), expected, (up, free, i))
                    worst[i] = max(expected)
                self.assertEqual(family.best(free, iter(stages)), min(stages, key=worst.get, default=None))
        self.assertEqual(checked, 40)

    def test_diamond_out_of_index_order(self):
        # Stage 2 precedes 0 and 3, which both precede 1.
        rows = [3, 2, 15, 10]
        family = Family(rows, Budget())
        rows.clear()
        self.assertEqual(family.up, (3, 2, 15, 10))
        self.assertEqual(family.down, (5, 15, 4, 12))
        self.assertEqual(family.split(family.all, 2), (1, 5))
        self.assertEqual(family.count(family.all), 6)
        self.assertEqual(family.split(family.all, 1), (5, 1))
        self.assertEqual(family.best(family.all, [1, 3, 0]), 3)
        self.assertEqual(family.best(family.all, [2, 1]), 2)
        self.assertEqual(family.count(0b0110), 3)

    def test_independent_stages_and_empty_order(self):
        family = Family([1 << i for i in range(65)], Budget())
        self.assertEqual(family.count(family.all), 2 ** 65)
        self.assertEqual(family.split(family.all, 64), (2 ** 64, 2 ** 64))
        empty = Family((), Budget())
        self.assertEqual(empty.count(0), 1)
        self.assertIsNone(empty.best(0, []))

    def test_invalid_relations_and_queries(self):
        for up in (None, [True], [1.0], [-1], [3], [0], [3, 3], [3, 6, 4]):
            with self.subTest(up=up), self.assertRaises(ValueError):
                Family(up, Budget())
        family = Family([3, 2], Budget())
        for mask in (None, True, 1.0, -1, 4):
            with self.assertRaises(ValueError):
                family.count(mask)
            with self.assertRaises(ValueError):
                family.best(mask, [])
        for i in (False, 0.0, -1, 1, 2):
            with self.assertRaises(ValueError):
                family.split(1, i)
            with self.assertRaises(ValueError):
                family.best(1, [0, i])

    def test_limits_never_give_partial_counts(self):
        with self.assertRaises(Limit):
            Family([1], Budget(work=0))
        budget = Budget()
        family = Family([3, 2, 4], budget)
        with patch('upsets._MAX_COUNTS', 2), self.assertRaises(Limit):
            family.count(7)
        self.assertEqual(family.count(7), 6)
        budget.work = budget.used
        with self.assertRaises(Limit):
            family.count(7)
        with self.assertRaises(Limit):
            family.split(7, 1)
        with self.assertRaises(Limit):
            family.best(7, [1, 2])


if __name__ == '__main__':
    unittest.main()
