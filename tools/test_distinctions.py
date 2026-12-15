"""New inference and trust boundaries for possibilities.py."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'))
from possibilities import explore, brief
from distinctions import derive


def row(i, r, value, record='同一份'):
    return dict(id=str(i), record=record, facts=r, result=value)


class Tests(unittest.TestCase):
    def test_minimal_both_independent(self):
        cases = dict(rows=[row(i, dict(a=a,b=b,c=c), v) for i,(a,b,c,v) in
                           enumerate([('x','x','x','n'), ('y','x','y','p'), ('x','y','y','p')])])
        data = explore(dict(source='有人收走同一份。', cases=dict(anchor='收走', **cases)))
        self.assertEqual(data['cases']['extra_keys'], [[2],[0,1]])
        probe = data['cases']['probe']
        self.assertEqual(probe['status'], 'ask')
        self.assertEqual(probe['ranked'][0]['bits'], 1)
        self.assertEqual(probe['scenes']['V1']['reachable'], 'unverified')
        self.assertFalse(data['adopted'])

    def test_induced_equality(self):
        # All four observations needed, no simple role predicts the outcome.
        rows = [row(i, dict(u=a,v=b), str(a==b)) for i,(a,b) in
                enumerate([('a','a'),('a','b'),('b','a'),('b','b')])]
        self.assertEqual(derive(dict(rows=rows))['extra_keys'], [[0,1]])
        r = derive(dict(rows=rows,domains=dict(u='同类',v='同类')))
        self.assertEqual(r['columns'][2]['same'], ['u','v'])
        self.assertEqual(r['extra_keys'], [[2],[0,1]])

    def test_missing_and_different_records(self):
        rows = [row(1,{},'a'), row(2,{},'b')]
        self.assertEqual(derive(dict(rows=rows))['status'], 'missing')
        rows[1]['record'] = '另一份'
        self.assertEqual(derive(dict(rows=rows))['status'], 'no_collision')
        rows[0]['facts'] = {'没取到':'?'}
        with self.assertRaises(ValueError):
            derive(dict(rows=rows))

    def test_source_only_and_wrong_quote(self):
        result = explore(dict(source='先登记，再分配。'))
        self.assertIn('志愿与录取', brief(result))
        pair = result['analogies']['suggested'][0]['actions']
        pair[0]['quote'] = '已同意'
        with self.assertRaises(ValueError):
            explore(dict(source='先登记，再分配。', flows=[pair]))
        self.assertFalse(explore(dict(source='我想学法语。'))['analogies']['suggested'])


if __name__ == '__main__':
    unittest.main()
