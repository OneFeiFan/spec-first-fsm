"""Hand-counted examples for the direct support oracle."""

import unittest

if __package__:
    from .support_oracle import counts, split
else:
    from support_oracle import counts, split


class SupportOracle(unittest.TestCase):
    def test_empty_dimensions(self):
        self.assertEqual(counts(0, 0, [1]), [1])
        self.assertEqual(counts(0, 2, [15]), [4])
        self.assertEqual(split(0, 2, [15], 0, 1), [2])
        self.assertEqual(counts(1, 0, [1, 1]), [1, 0])

    def test_all_two_fact_boolean_functions(self):
        # Two constants, each projection and its negation, then ten using both.
        self.assertEqual(counts(2, 1, [3] * 4), [2, 2, 2, 10])
        self.assertEqual(split(2, 1, [3] * 4, 2, 0), [1, 1, 1, 5])

    def test_fact_and_row_order(self):
        allowed = [1, 1, 8, 8]
        self.assertEqual(counts(2, 2, allowed), [0, 0, 1, 0])
        self.assertEqual(split(2, 2, allowed, 1, 0), [0, 0, 0, 0])
        self.assertEqual(split(2, 2, allowed, 2, 0), [0, 0, 1, 0])

    def test_joint_permissions(self):
        # The only legal pairs are (1,2), (1,3), (2,2), and (2,3).
        allowed = [0b0110, 0b1100]
        self.assertEqual(counts(1, 2, allowed), [1, 3])
        self.assertEqual(split(1, 2, allowed, 0, 0), [0, 2])
        self.assertEqual(split(1, 2, allowed, 0, 1), [1, 1])
        self.assertEqual(split(1, 2, allowed, 1, 1), [1, 3])

    def test_invalid_inputs(self):
        for args in [(-1, 1, []), (0, -1, [1]), (1, 1, [1]),
                     (0, 1, [0]), (0, 1, [-1]), (0, 1, [4])]:
            with self.assertRaises(ValueError):
                counts(*args)
        for row, op in [(-1, 0), (2, 0), (1, -1), (1, 1)]:
            with self.assertRaises(ValueError):
                split(1, 1, [3, 3], row, op)

    def test_reject_oversized_table_before_enumerating(self):
        allowed = [3] * 15 + [15]
        with self.assertRaisesRegex(ValueError, "100000"):
            counts(4, 2, allowed)
        with self.assertRaisesRegex(ValueError, "100000"):
            split(4, 2, allowed, 0, 0)


if __name__ == "__main__":
    unittest.main()
