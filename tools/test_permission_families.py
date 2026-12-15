"""Check partitions against explicit policies in tiny permission domains."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from permission_families import partition
from premises import Budget


class PermissionFamilies(unittest.TestCase):
    def policies(self, boxes):
        seen = set()
        for box in boxes:
            choices = []
            for mask in box:
                self.assertGreater(mask, 0)
                choices.append([j for j in range(mask.bit_length()) if mask & (1 << j)])
            for policy in product(*choices):
                self.assertNotIn(policy, seen, 'overlapping boxes')
                seen.add(policy)
        return seen

    def split(self, boxes, rows, flag):
        original = [box[:] for box in boxes]
        scope = rows[:]
        before = self.policies(boxes)
        expected = {p for p in before if all(flag & (1 << p[r]) for r in rows)}
        yes, no = partition(boxes, rows, flag, Budget())
        self.assertEqual(boxes, original)
        self.assertEqual(rows, scope)
        accepted, denied = self.policies(yes), self.policies(no)
        self.assertEqual(accepted, expected)
        self.assertEqual(denied, before - expected)
        self.assertTrue(accepted.isdisjoint(denied))
        self.assertEqual(accepted | denied, before)
        if not accepted:
            self.assertEqual(yes, [])
        if not denied:
            self.assertEqual(no, [])
        return yes, no

    def test_two_denials_leave_the_counterexamples_unspecified(self):
        _, first = self.split([[3, 3, 3, 2]], [0, 1], 2)
        self.assertEqual(len(self.policies(first)), 6)
        _, second = self.split(first, [1, 2], 2)
        # Row 1 alone can refute both rules, or rows 0 and 2 can refute one each.
        self.assertEqual(self.policies(second), {
            (0, 0, 0, 1), (0, 0, 1, 1), (1, 0, 0, 1), (1, 0, 1, 1),
            (0, 1, 0, 1),
        })

    def test_joint_vectors_retain_correlations(self):
        # At row 0 the two actions agree. At row 1 exactly one is permitted.
        yes, no = self.split([[0b1001, 0b0110]], [0, 1], 0b1010)
        self.assertEqual(self.policies(yes), {(3, 1)})
        self.assertEqual(self.policies(no), {(0, 1), (0, 2), (3, 2)})
        _, both_denied = self.split(no, [0, 1], 0b1100)
        self.assertEqual(self.policies(both_denied), {(0, 1), (0, 2)})

    def test_all_two_row_binary_policies_and_successive_rules(self):
        rules = list(product(([0], [1], [0, 1]), (1, 2)))
        for box in product(range(1, 4), repeat=2):
            for rows, flag in rules:
                for branch in self.split([list(box)], rows, flag):
                    for again, other in rules:
                        self.split(branch, again, other)

    def test_all_two_row_joint_domains(self):
        for box in product(range(1, 16), repeat=2):
            for flag in (0b1010, 0b1100, 0b0101, 0b0011):
                with self.subTest(box=box, flag=flag):
                    self.split([list(box)], [0, 1], flag)


if __name__ == '__main__':
    unittest.main()
