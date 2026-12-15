"""Hand-calculated and exhaustive checks of the balance reference."""

from itertools import product
import unittest

if __package__:
    from .balance_oracle import gap
else:
    from balance_oracle import gap


def exhaustive_gap(edges, need, returned):
    """Try leaving each requested unit open or using any eligible return."""
    units = [i for i, count in enumerate(need) for _ in range(count)]
    stock = list(returned)

    def visit(k):
        if k == len(units):
            return 0
        best = 1 + visit(k + 1)
        for j, count in enumerate(stock):
            if count and (units[k], j) in edges:
                stock[j] -= 1
                best = min(best, visit(k + 1))
                stock[j] += 1
        return best

    return visit(0)


class BalanceOracle(unittest.TestCase):
    def test_empty_sides(self):
        self.assertEqual(gap([], [], [2]), 0)
        self.assertEqual(gap([], [1, 2], []), 3)

    def test_reassign_flexible_need(self):
        # Need 1 can only use return 0. Move need 0 to return 1.
        edges = iter([(0, 0), (0, 1), (1, 0), (0, 0)])
        self.assertEqual(gap(edges, [2, 1], [2, 1]), 0)

    def test_shared_returns_and_unusable_surplus(self):
        edges = {(0, 0), (1, 0), (2, 1)}
        self.assertEqual(gap(edges, [2, 3, 1], [3, 4]), 2)

    def test_invalid_inputs(self):
        for edges, need, returned in [
            ([], [-1], []), ([], [], [1.5]),
            ([(-1, 0)], [1], [1]), ([(0, 1)], [1], [1]),
        ]:
            with self.assertRaises(ValueError):
                gap(edges, need, returned)

    def test_all_two_by_two_graphs(self):
        pairs = list(product(range(2), repeat=2))
        for mask in product((False, True), repeat=4):
            edges = {pair for pair, keep in zip(pairs, mask) if keep}
            for counts in product(range(3), repeat=4):
                need, returned = counts[:2], counts[2:]
                self.assertEqual(gap(edges, need, returned),
                                 exhaustive_gap(edges, need, returned),
                                 (edges, need, returned))


if __name__ == "__main__":
    unittest.main()
