"""Focused checks for incomplete, conflicting and filtered observations."""
from pathlib import Path
import json
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(SKILL / 'scripts'))

from cross_check import infer
from possibilities import explore, brief
from premises import Budget


class Crossing(unittest.TestCase):
    def setUp(self):
        self.case = json.loads((SKILL / 'assets/possibilities/collection.json').read_text('utf8'))
        self.row = self.case['crossing']

    def examine(self, **updates):
        return infer(self.case['source'], dict(self.row, **updates))

    def test_end_to_end(self):
        report = explore(self.case)
        c = report['crossing']
        self.assertEqual(c['hypotheses'], 2)
        q, = c['proposals']
        self.assertEqual((q['code'], q['bits'], q['differences']), ('10', 1, ['10']))
        self.assertEqual({p['result'] for p in q['witnesses']}, set(self.row['results']))
        self.assertEqual({tuple(p['if_any'][0]) for p in q['witnesses']},
                         {('师傅已经修好琴',), ('师傅已经修好琴', '琴已经在店里')})
        self.assertIn('琴仍在店外的修理处', brief(report))
        self.assertFalse(report['adopted'] or report['frozen'])

    def test_relax_one_exclusion(self):
        self.row['excluded'] = {'10': '以为只在本店修琴'}
        result = explore(self.case)
        c = result['crossing']
        self.assertEqual(c['status'], 'review')
        self.assertFalse(c['proposals'])
        self.assertEqual(c['hidden'][0]['additional'], 1)
        self.assertIn('以为只在本店修琴', brief(result))

    def test_filter_before_ranking(self):
        self.assertEqual(self.examine(excluded={'11':'超出范围'})['status'], 'conflict')
        self.assertEqual(self.examine(yes=['00'])['status'], 'conflict')
        result = self.examine(no=['00'], excluded={'10':'暂不涉及'})
        self.assertEqual([p['code'] for p in result['proposals']], ['01'])
        self.assertEqual(infer(self.case['source'], self.row, Budget(work=0))['status'], 'unknown')
        for field, value in [('yes', ['1']), ('no', []), ('anchor','无关'),
                             ('excluded', {'10': ''}), ('results', ['取','取'])]:
            with self.assertRaises(ValueError):
                self.examine(**{field: value})

    def test_three_factors_compete(self):
        result = self.examine(factors=self.row['factors'] + [['已试琴', '未试琴']],
                              yes=['111'], no=['000', '001'], excluded={'110':'先核对流程'})
        self.assertEqual(result['status'], 'ask')
        ranks = result['proposals']
        self.assertTrue(ranks)
        self.assertTrue(all(a['bits'] >= b['bits'] for a,b in zip(ranks, ranks[1:])))
        for p in ranks:
            self.assertNotIn(p['code'], {'111','000','001','110'})
            self.assertIn(p['code'], p['differences'])


if __name__ == '__main__':
    unittest.main()
