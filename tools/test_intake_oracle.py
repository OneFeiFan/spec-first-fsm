"""Compare admission decisions with tiny explicit half-open calendars."""
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'))
from intake_effect import distinguish
from premises import Budget


def calendar(specs):
    rows = []
    for i, (start, end, tag) in enumerate(specs):
        row = dict(id=chr(97+i), name=f'场次{i+1}', start=start, end=end,
                   stage='pending' if tag == 'P' else 'confirmed')
        if type(tag) is int:
            row['cost'] = tag
        rows.append(row)
    return rows


def clashes(rows):
    # Use occupied unit slots, independent of the production overlap test.
    slots = {r['id']: set(range(r['start'], r['end'])) for r in rows}
    return {frozenset((a, b)) for a, b in combinations(slots, 2) if slots[a] & slots[b]}


def exhaustive(rows):
    costs = {r['id']: r['cost'] for r in rows if r['stage'] == 'confirmed' and 'cost' in r}
    feasible = {}
    for n in range(len(costs)+1):
        for removed in combinations(costs, n):
            kept = [r for r in rows if r['id'] not in removed]
            tight = [r for r in kept if r['stage'] == 'confirmed']
            if clashes(tight):
                continue
            pairs = clashes(kept)
            if pairs:
                rank = sum(costs[k] for k in removed), n
                feasible.setdefault(rank, {})[frozenset(removed)] = pairs
    if feasible:
        best = min(feasible)
        return best, feasible[best]
    return None


class IntakeOracle(unittest.TestCase):
    def compare(self, specs):
        rows = calendar(specs)
        expected = exhaustive(rows)
        original = deepcopy(rows)
        actual = distinguish(rows, Budget())
        self.assertEqual(rows, original)
        if expected is None:
            self.assertIsNone(actual)
            return None
        rank, witnesses = expected
        self.assertIsInstance(actual, dict)
        absent = actual['absent']
        self.assertIsInstance(absent, list)
        self.assertEqual(len(absent), len(set(absent)))
        self.assertIs(type(actual['cost']), int)
        self.assertEqual((actual['cost'], len(absent)), rank)
        self.assertIn(frozenset(absent), witnesses)
        self.assertEqual(len(actual['pair']), 2)
        self.assertIn(frozenset(actual['pair']), witnesses[frozenset(absent)])
        return rank

    def test_fixed_and_touching_intervals(self):
        cases = [
            # Mandatory confirmed bookings already force a warning either way.
            ([(2, 4, 'F'), (1, 3, 'F'), (2, 4, 'P')], None),
            ([(1, 2, 'F'), (4, 5, 'P')], None),
            ([(1, 3, 2), (3, 5, 'P'), (5, 6, 'F')], None),
            # A pair of provisional bookings suffices even with no fixed overlap.
            ([(1, 4, 'P'), (6, 7, 'F'), (2, 3, 'P')], (0, 0)),
            # Dropping the cheaper confirmed row would also remove the only witness.
            ([(1, 4, 1), (3, 5, 9), (1, 2, 'P')], (9, 1)),
            # A fixed row prevents retaining the only possible witness.
            ([(1, 4, 1), (3, 5, 'F'), (1, 2, 'P')], None),
        ]
        for specs, rank in cases:
            with self.subTest(specs=specs):
                self.assertEqual(self.compare(specs), rank)

    def test_cost_precedes_cardinality(self):
        for cost, rank in [(2, (2, 1)), (3, (2, 2))]:
            specs = [(1, 5, cost), (1, 3, 1), (3, 5, 1), (6, 7, 'F'), (6, 7, 'P')]
            with self.subTest(cost=cost):
                self.assertEqual(self.compare(specs), rank)

    def test_two_tiny_calendars_with_all_three_row_assignments(self):
        # Each variable row may be pending, fixed or removable at either cost.
        layouts = [
            [(1, 3), (2, 5), (4, 7), (6, 8), (2, 4)],
            [(4, 5), (1, 7), (2, 3), (3, 4), (5, 6)],
        ]
        for times in layouts:
            for tags in product(('P', 'F', 1, 3), repeat=3):
                specs = [(s, e, t) for (s, e), t in zip(times, ('P', *tags, 'F'))]
                with self.subTest(specs=specs):
                    self.compare(specs)


if __name__ == '__main__':
    unittest.main(verbosity=2)
