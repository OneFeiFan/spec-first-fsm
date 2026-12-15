"""Which single operations would need to read which pre-state bits?"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from memory_access import diagnose, replay_plan
from premises import Budget


def two_field():
    return dict(source='初次不能领。贴签再存档后可以领。直接存档后不能领。贴签后直接领取不行。',
                facts=dict(x='纸上贴签', y='已记档号', z='无关条件'), initial=[],
                actions=dict(post=dict(text='贴签', anchor='贴签', set=['x', 'y'], clear=[], fixed=True),
                             store=dict(text='存档', anchor='存档', set=[], clear=['x', 'y'], fixed=True),
                             take=dict(text='领取', anchor='领', test=[], set=[], clear=[])),
                examples=[dict(id=str(i), status='given', trace=steps, allow=ok, quote=quote)
                          for i, (steps, ok, quote) in enumerate([
                              (['take'], False, '初次不能领'),
                              (['post', 'store', 'take'], True, '贴签再存档后可以领'),
                              (['store', 'take'], False, '直接存档后不能领'),
                              (['post', 'take'], False, '贴签后直接领取不行')])])


class Access(unittest.TestCase):
    def test_two_interchangeable_fields(self):
        m = two_field()
        r = diagnose(m, Budget(), size=2, fields=['x', 'y', 'z'])
        self.assertEqual(r['status'], 'alternatives')
        self.assertEqual([a['reads'] for a in r['solutions']], [['store:x'], ['store:y']])
        self.assertFalse(r['required_in_every_solution'])
        for row in r['solutions']:
            name, = row['reads']
            self.assertEqual(row['without'][name], dict(reads=[], outcome='unsat'))
            item = row['program']['operations']
            self.assertEqual(item['store']['read'], [name[-1]])
            self.assertEqual(item['post']['read'], [])
            self.assertEqual(item['take']['read'], [])
            self.assertEqual(set(item['store']['table']), {'0', '1'})
            self.assertTrue(replay_plan(m, row['program'], Budget()))

    def test_extra_state_and_fewer_reads(self):
        m = two_field()
        larger = diagnose(m, Budget(), size=3, fields=['x', 'y'])
        self.assertEqual(larger['status'], 'sufficient')
        self.assertFalse(larger['solutions'][0]['reads'])
        no_field = diagnose(m, Budget(), size=2, fields=['z'])
        self.assertEqual(no_field['status'], 'insufficient')
        single = diagnose(m, Budget(), size=2, fields=['x'])
        self.assertEqual(single['required_in_every_solution'], ['store:x'])

    def test_unfinished_is_not_required(self):
        r = diagnose(two_field(), Budget(), size=2, fields=['x', 'y'], limit=1)
        self.assertEqual(r['status'], 'partial')
        self.assertNotIn('required_in_every_solution', r)
        self.assertFalse(r['adopted'] or r['frozen'])
        with self.assertRaises(ValueError):
            diagnose(two_field(), Budget(), size=2, fields=['x', 'x'])


if __name__ == '__main__':
    unittest.main()
