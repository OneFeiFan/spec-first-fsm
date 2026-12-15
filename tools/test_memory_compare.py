"""Independent cross-family witnesses, including forced differences."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from memory_compare import compare
from premises import Budget


def form(examples):
    m = dict(source='已知的流程。', facts=dict(x='材料甲', y='材料乙'), initial=[],
             actions={k: dict(text=k, anchor='流程', set=add, clear=clear, test=[], fixed=k != 't')
                      for k, add, clear in [('a', ['x','y'], []), ('b', ['x'], []),
                                            ('c', [], ['x','y']), ('t', [], [])]})
    m['examples'] = [dict(id='e' + str(i), status='given', quote='已知的流程',
                          trace=list(word), allow=result) for i,(word,result) in enumerate(examples)]
    return m


def trial(m, size=2, **kw):
    return compare(m, Budget(), size=size, left=['c:x'], right=['c:y'], **kw)


class Family(unittest.TestCase):
    def test_new_bit_separates_all(self):
        # t at fresh, a, b, c all fail, forcing memory zero in all four.
        # ac requires 1. On b, only x has become true.
        m = form([('t', False), ('at', False), ('bt', False), ('ct', False), ('act', True)])
        r = trial(m)
        self.assertEqual(r['status'], 'must_differ')
        self.assertFalse(r['common_possible'])
        self.assertEqual(r['question']['steps'], ['b', 'c', 't'])
        self.assertEqual([set(a) for a in r['question']['answers']], [{'true'}, {'false'}])
        self.assertTrue(r['question']['forces_design'])

    def test_identical_for_all_encodings(self):
        r = trial(form([('t', True)]), size=1)
        self.assertEqual(r['status'], 'same_only')
        self.assertTrue(r['common_possible'] and r['complete'])
        self.assertNotIn('question', r)

    def test_distinct_realizations_of_the_same_scheme(self):
        m = form([('t', False), ('at', True)])
        r = trial(m)
        self.assertEqual(r['status'], 'both')
        self.assertEqual(len(r['agreement']), 2)
        self.assertFalse(r['question']['forces_design'])
        # Exhaust the two-memory truth table up to the first disagreement.
        # At entry all of a,b,c read no old marks. The observed a sets memory 1.
        possible = set()
        for b, c in product((False, True), repeat=2):
            possible.add((False, True, b, c))
        steps = r['question']['steps']
        self.assertIn(steps, [['b','t'], ['c','t']])
        results = {str(v[2 if steps[0] == 'b' else 3]).lower() for v in possible}
        self.assertTrue(all(set(a) == results for a in r['question']['answers']))
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_ineligible_and_unknown(self):
        m = form([('t', False), ('at', True)])
        r = trial(m, size=1)
        self.assertEqual((r['status'], r['cannot_fit']), ('infeasible', [0,1]))
        v = trial(m, depth=1)
        self.assertEqual(v['status'], 'unknown')
        self.assertNotIn('question', v)
        self.assertTrue(v['common_possible'])
        with self.assertRaisesRegex(ValueError, '读取位置'):
            compare(m, Budget(), size=2, left=['unlisted:x'], right=[])


if __name__ == '__main__':
    unittest.main()
