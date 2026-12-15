"""Evidence gates for constraints that affect every candidate relation table."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from join_rules import solve
from premises import Budget
from reply_review import make


FIELD = '登记甲乙两份名单'
LAW = '甲乙名单相同'
COUNT = '每人恰好登记一项'
OBS = '小林在甲名单中且获准'
ASK = '能获准吗'


def model():
    return dict(
        source='。'.join((FIELD, LAW, COUNT, OBS, ASK)) + '？',
        types=dict(p='人', s='事项'),
        links={k: {'from': 'p', 'to': 's', 'name': name, 'anchor': FIELD}
               for k, name in [('a', '甲名单'), ('b', '乙名单')]},
        task={'from': 'p', 'to': 's', 'anchor': ASK, 'ask': ASK},
        laws=[dict(anchor=LAW, left=['a'], right=['b'], op='equal')],
        records=dict(old=dict(anchor=OBS, basis='given', counts=dict(p=1, s=1),
                              facts={'a': {'yes': [[0, 0]]}}, labels=[[0, 0, True]])))


def bind(m, *, law='stated', count='stated', observation='stated'):
    kinds = {FIELD: 'context', LAW: law, COUNT: count, OBS: observation, ASK: 'uncertain'}
    claims = [dict(id=q, topic=q, turn='opening', quote=q, statement=q, kind=kind)
              for q, kind in kinds.items()]
    review = make(dict(id='evidence', opening=m['source'], turns=[]),
                  dict(claims=claims, questions=[]))
    refs = [m['task'], *m['links'].values(), *m['laws'], *m['records'].values()]
    m['record'] = dict(topic='eligibility', seal=review['seal'],
                       anchors={row['anchor']: row['anchor'] for row in refs})
    return review


class JoinEvidence(unittest.TestCase):
    def test_unconfirmed_equality_cannot_make_missing_membership_robust(self):
        for kind in ('reported', 'uncertain', 'proposal', 'context'):
            with self.subTest(kind=kind):
                m = model()
                with self.assertRaisesRegex(ValueError, '明确陈述'):
                    solve(m, Budget(), scope=1, review=bind(m, law=kind))
        m = model()
        m['laws'] = []
        r = solve(m, Budget(), scope=1, review=bind(m, law='reported'))
        b = next(v for v in r['hypotheses'].values() if v['rule']['paths'] == [['b']])
        self.assertEqual((r['status'], b['given']), ('ask', 'contingent'))

    def test_both_directions_require_evidence_for_bounds(self):
        for side in ('out', 'back'):
            for mode in ('one', 'some', 'lone'):
                with self.subTest(side=side, mode=mode):
                    m = model()
                    m['links']['b'].update(anchor=COUNT, **{side: mode})
                    with self.assertRaisesRegex(ValueError, '明确陈述'):
                        solve(m, Budget(), scope=1, review=bind(m, count='reported'))

    def test_confirmed_constraints_allow_plain_context_and_question(self):
        m = model()
        m['links']['a'].update(out='set', back='set')
        m['links']['b'].update(anchor=COUNT, out='one')
        r = solve(m, Budget(), scope=1, review=bind(m))
        self.assertEqual(r['status'], 'constant')
        self.assertTrue(r['given_only'])
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_unbound_check_includes_words_around_clipped_anchor(self):
        for q, phrase in ((LAW, '听说' + LAW), (LAW, LAW + '？'), (COUNT, '可能' + COUNT)):
            with self.subTest(phrase=phrase):
                m = model()
                if q == COUNT:
                    m['links']['a'].update(anchor=COUNT, back='lone')
                m['source'] = m['source'].replace(q, phrase)
                with self.assertRaisesRegex(ValueError, '未定'):
                    solve(m, Budget(), scope=1)

    def test_only_assumed_observation_can_use_reported_source(self):
        m = model()
        review = bind(m, observation='reported')
        with self.assertRaisesRegex(ValueError, '明确陈述'):
            solve(m, Budget(), scope=1, review=review)
        m['records']['old']['basis'] = 'assumed'
        r = solve(m, Budget(), scope=1, review=review)
        self.assertEqual({v['given'] for v in r['hypotheses'].values()}, {'no_examples'})
        self.assertTrue(r['excluded_by_assumptions'])

    def test_tentative_stated_law_still_stops_at_review(self):
        m = model()
        m['source'] = m['source'].replace(LAW, '据说' + LAW)
        r = solve(m, Budget(), scope=1, review=bind(m))
        self.assertEqual((r['status'], r['review']['state']), ('withheld', 'review'))
        self.assertNotIn('given_only', r)


if __name__ == '__main__':
    unittest.main()
