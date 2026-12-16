import json
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(SKILL / 'scripts'))
from possibilities import explore, brief
from first_record import infer


class FirstRecord(unittest.TestCase):
    def setUp(self):
        self.case = json.loads((SKILL/'assets/possibilities/roster.json').read_text('utf8'))

    def examine(self, **changes):
        return infer(self.case['source'], dict(self.case['start'], **changes))

    def test_compare_starts(self):
        result = explore(self.case)
        r = result['start']
        self.assertEqual(r['status'], 'ask')
        self.assertEqual(r['common'], ['签到名与成员的对照'])
        self.assertEqual([s['steps'] for s in r['explanations']], [[1,2,4],[1,3,4]])
        self.assertIn('本次点名册', brief(result))
        self.assertEqual([len(s['needs']) for s in r['explanations']], [2,3])
        self.assertFalse(result['adopted'] or result['frozen'])

    def test_cycle_cannot_bootstrap_itself(self):
        steps = [dict(needs=['未到'],gives='全员'),dict(needs=['全员'],gives='未到')]
        args = dict(steps=steps,goal='未到',available=[])
        r = self.examine(**args,offers=[])
        self.assertEqual(r['status'],'missing')
        self.assertEqual(r['missing'],[])
        self.assertCountEqual(r['blocked'],['全员','未到'])
        self.assertEqual(self.examine(**args,offers=['全员'])['explanations'],
                         [dict(needs=['全员'],steps=[2])])

    def test_order_and_missing_source(self):
        steps = [dict(needs=['全员'],gives='未到'),dict(needs=['名单'],gives='全员')]
        args = dict(steps=steps,goal='未到',offers=['无关'])
        self.assertEqual(self.examine(**args,available=[])['missing'],['名单'])
        r = self.examine(**args,available=['名单'])
        self.assertEqual(r['status'],'covered')
        self.assertEqual(r['explanations'],[dict(needs=[],steps=[2,1])])

    def test_reject_self_and_excessive_scope(self):
        for fields in [dict(offers=['这次缺席的人']),dict(offers=['门口签到表']),
                       dict(offers=list('123456789')),dict(steps=[dict(needs=[],gives='补票')])]:
            with self.assertRaises(ValueError):
                self.examine(**fields)


if __name__ == '__main__':
    unittest.main()
