"""A total DNF spelling must not create decisions for excluded or unreachable rows."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
import learn_rules
import attribute_explore
from finite_rules import predicate
from premises import Budget
from scoped_rules import capture, bind
from spec_only import digest


def twin():
    return dict(source='这次只接新生咨询。新生不可能已毕业。有一人能办。', attributes={'alum': ['已毕业', '未毕业']},
                ask=dict(anchor='咨询', question='能办吗？', yes='能办', no='不能办'),
                records=[dict(id='one', known={}, outcome=True, quote='有一人能办')],
                rules=[dict(id='outside', when=dict(alum=True), then=None, quote='新生不可能已毕业')],
                case=dict(known=dict(alum=True), quote='新生'))


def delivery():
    return dict(source='开门。签到。结束。直接申领不行。签到后可申领。', initial=['open'],
                facts=dict(open='开门', inbook='签到', got='已领'),
                actions=dict(sign=dict(text='签到', anchor='签到', set=['inbook'], clear=[], fixed=True),
                             close=dict(text='结束', anchor='结束', set=[], clear=['open'], fixed=True),
                             get=dict(text='申领', anchor='申领', set=['got'], clear=[], requires=['open'])),
                examples=[dict(id='bad', quote='直接申领不行', trace=['get'], allow=False, status='given'),
                          dict(id='ok', quote='签到后可申领', trace=['sign', 'get'], allow=True,
                               status='given')])


class Scoped(unittest.TestCase):
    def test_always_true_with_a_hole(self):
        m = twin()
        r = attribute_explore.solve(m, Budget())
        w, = r['worlds']
        self.assertIs(predicate(w['rule']), True)
        self.assertNotIn('predicate', w)
        card = capture(m, r, w['id'], Budget())
        self.assertEqual(card['allow'], [[]])
        f = bind(m, json.loads(json.dumps(card)), Budget())
        self.assertEqual(f({'alum': False}), dict(status='allow'))
        self.assertEqual(f({'alum': True}), dict(status='outside', reason='excluded', by=['outside']))
        for v in [{}, {'alum': 0}, dict(alum=False, other=True)]:
            with self.assertRaisesRegex(ValueError, '全部事实'):
                f(v)

    def test_empty_record_and_input_change(self):
        m = twin()
        r = attribute_explore.solve(m, Budget())
        w, = r['worlds']
        artifact = capture(m, r, w['id'], Budget())
        artifact['allow'].append(['alum'])
        artifact.pop('seal')
        artifact['seal'] = digest(artifact)
        with self.assertRaisesRegex(ValueError, '学习结果'):
            bind(m, artifact, Budget())
        m['source'] += '新增范围。'
        with self.assertRaisesRegex(ValueError, '当前材料'):
            capture(m, r, w['id'], Budget())

    def test_unreachable_guard_and_refusal_are_distinct(self):
        m = delivery()
        r = learn_rules.solve(m, Budget())
        for w in r['worlds']:
            card = capture(m, r, w['id'], Budget())
            self.assertNotIn('predicate', w)
            run = bind(m, card, Budget())
            self.assertEqual(run(dict(open=True, inbook=True, got=False)), dict(status='allow'))
            self.assertEqual(run(dict(open=True, inbook=False, got=False)), dict(status='deny'))
            self.assertEqual(run(dict(open=False, inbook=False, got=False)),
                             dict(status='outside', reason='hard_guard'))
            self.assertEqual(run(dict(open=True, inbook=False, got=True)),
                             dict(status='outside', reason='unreachable'))
            self.assertFalse(card['frozen'] or card['adopted'])

    def test_tampering_and_witness_replay(self):
        m = delivery()
        r = learn_rules.solve(m, Budget(), branches=1, width=1)
        r = json.loads(json.dumps(r))
        w = r['worlds'][0]
        forged = deepcopy(r)
        forged['worlds'][0]['rule'] = [[]]
        with self.assertRaisesRegex(ValueError, '重放明确'):
            capture(m, forged, w['id'], Budget())
        j = r['contexts'].index(['got', 'open'])
        self.assertIs(w['decisions'][j], None)
        w['decisions'][j] = True
        with self.assertRaisesRegex(ValueError, '候选表不同'):
            capture(m, r, w['id'], Budget())


if __name__ == '__main__':
    unittest.main()
