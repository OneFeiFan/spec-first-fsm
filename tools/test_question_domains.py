"""A question needs one feasible lead-in, shared by all remaining hypotheses."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from question_cost import after_reply, select


def test_table():
    worlds = dict(zip('abc', 'XYZ'))
    def item(bits, **kw):
        return dict(replies={k: [v] for k, v in zip(worlds, bits)}, **kw)

    return dict(worlds=worlds, questions={
        'initial': item('011'),
        'next': item('001', domains=[['a'], ['b', 'c']]),
        'never': item('101', domains=[])
    })


class GuardedQuestions(unittest.TestCase):
    def test_conditional(self):
        m = test_table()
        result = select(m, mode='exact')
        self.assertEqual(result['unavailable'], ['never', 'next'])
        self.assertEqual(result['next'], 'initial')
        self.assertEqual(result['worst_cost'], 2)
        self.assertIsNone(result['policy'][result['policy']['0']['after']['0']]['next'])
        self.assertEqual(result['policy'][result['policy']['0']['after']['1']]['next'], 'next')
        self.assertEqual(after_reply(m, 'next', '0')['status'], 'review')
        updated = after_reply(m, 'initial', '1')['model']
        self.assertEqual(updated['questions']['next']['domains'], [['b', 'c']])
        self.assertEqual(select(updated)['next'], 'next')
        self.assertEqual(m['questions']['next']['domains'], [['a'], ['b', 'c']])

    def test_covering_union_not_a_path(self):
        m = test_table()
        m['questions']['next']['domains'] = [['a', 'b'], ['a', 'c']]
        v = select(m, mode='exact')
        self.assertEqual(v['status'], 'blocked')
        self.assertEqual(v['obstruction']['path'], [['initial', '1']])
        self.assertIn('next', v['obstruction']['unavailable'])

    def test_held_and_unknown(self):
        m = test_table()
        m['questions']['next']['deferred'] = True
        v = select(m, mode='exact')
        self.assertEqual(v['status'], 'blocked')
        self.assertEqual(v['protected'], ['initial'])
        for groups in ([['z']], [['a', 'a']], [[]], [False], {}):
            with self.assertRaises(ValueError):
                m['questions']['next']['domains'] = groups
                select(m)


if __name__ == '__main__':
    unittest.main()
