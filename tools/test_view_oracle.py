"""Synthetic finite relations with hand-derived witness sizes."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from view_oracle import oracle


def binary(names):
    return {'fields': {name: {'values': ['0', '1']} for name in names}}


class ViewOracle(unittest.TestCase):
    def test_lost_pairing(self):
        m = binary('ab')
        self.assertEqual(oracle(m, [['a'], ['b']], ['a', 'b']), 4)
        self.assertIsNone(oracle(m, [['b', 'a']], ['a', 'b']))

    def test_shared_column_dependency(self):
        m = binary('abc')
        views = [['a', 'b'], ['b', 'c']]
        m['fds'] = [{'left': ['a'], 'right': ['c']}]
        self.assertEqual(oracle(m, views, ['a', 'c']), 4)
        m['fds'] = [{'left': ['b'], 'right': ['c']}]
        self.assertIsNone(oracle(m, views, ['a', 'c']))

    def test_cover_applies_to_each_table(self):
        m = binary('ab')
        self.assertEqual(oracle(m, [], ['a']), 2)
        m['fields']['b'] = {'values': ['0', '1', '2'], 'cover': True}
        self.assertEqual(oracle(m, [], ['a']), 6)
        self.assertIsNone(oracle(m, [], ['b']))

    def test_unequal_sizes_and_set_projection(self):
        # Each pair in 000 occurs among 001, 010, 100. Adding 000 is invisible.
        # Three rows are needed to cover the missing triple's three pairs,
        # and all three neighbours have a unique pair so none can be dropped.
        views = [['a', 'b'], ['a', 'c'], ['b', 'c']]
        self.assertEqual(oracle(binary('abc'), views, list('abc')), 7)

    def test_domain_bound(self):
        with self.assertRaisesRegex(ValueError, 'max_cells'):
            oracle(binary('abcd'), [], ['a'])
        with self.assertRaisesRegex(ValueError, 'max_cells'):
            oracle(binary('ab'), [], ['a'], max_cells=3)
        self.assertEqual(oracle(binary('ab'), [], ['a'], max_cells=4), 2)


if __name__ == '__main__':
    unittest.main()
