"""Small hand-computed cases for filtering, witnesses and information gain."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from hypothesis_space import analyze


def world(later, seen='ok', **answers):
    return dict(answers=answers, effects=dict(seen=seen, later=later))


class HypothesisSpace(unittest.TestCase):
    def test_observation_and_reply_filter_before_comparing(self):
        worlds = dict(a=world('wait', rule='one', when='today'),
                      b=world('send', rule='two', when='later'),
                      c=world('save', rule='two', when='today'),
                      d=world('stop', seen='error', rule='three', when='today'))
        r = analyze(worlds, observed=dict(seen='ok'))
        self.assertEqual((r['status'], r['active']), ('ask', ['a', 'b', 'c']))
        rule = next(row for row in r['ranked'] if row['question'] == 'rule')
        self.assertEqual(rule['options'], ['one', 'two'])
        self.assertEqual((rule['pair'], rule['changed'], rule['differences']),
                         (['a', 'c'], ['rule'], ['later']))
        self.assertEqual(r, analyze(dict(reversed(worlds.items())), observed=dict(seen='ok')))
        r = analyze(worlds, dict(when='today'), observed=dict(seen='ok'))
        self.assertEqual(r['active'], ['a', 'c'])
        self.assertEqual([row['question'] for row in r['ranked']], ['rule'])

    def test_distinct_consequences_and_clones(self):
        worlds = dict(a=world('a', first='yes', second='yes'),
                      b=world('b', first='yes', second='yes'),
                      c=world('c', first='no', second='yes'),
                      d=world('d', first='no', second='no'))
        ranked = analyze(worlds)['ranked']
        self.assertEqual([q['question'] for q in ranked], ['first', 'second'])
        self.assertEqual(ranked[0]['bits'], 1)
        self.assertAlmostEqual(ranked[1]['bits'], 0.811278124459)  # 3:1
        worlds.update(e=worlds['d'], f=worlds['d'])
        r = analyze(worlds)
        self.assertEqual(r['effects'], 4)
        self.assertEqual(r['ranked'], ranked)

    def test_overlap_and_pure_renaming(self):
        worlds = dict(a=world('send', rule='x', name='a'),
                      b=world('send', rule='y', name='b'),
                      c=world('save', rule='y', name='a'),
                      d=world('save', rule='y', name='b'))
        r = analyze(worlds)
        self.assertEqual([q['question'] for q in r['ranked']], ['rule'])
        self.assertAlmostEqual(r['ranked'][0]['bits'], 0.811278124459 - 0.5)
        self.assertEqual(analyze(dict(worlds, e=worlds['a']))['ranked'], r['ranked'])
        r = analyze(worlds, dict(rule='x'))
        self.assertEqual((r['status'], r['ranked']), ('review', []))
        r = analyze(dict(a=worlds['a'], b=worlds['b']))
        self.assertEqual((r['status'], r['active'], r['ranked']), ('review', ['a', 'b'], []))

    def test_prerequisite_requires_explicit_answer(self):
        worlds = dict(a=world('send', enabled='yes', channel='mail'),
                      b=world('save', enabled='yes', channel='inbox'),
                      c=world('none', seen='off', enabled='no'))
        requires = dict(channel=dict(enabled=['yes']))
        r = analyze(worlds, requires=requires)
        self.assertEqual([q['question'] for q in r['ranked']], ['enabled'])
        self.assertEqual(r['ranked'][0]['changed'], ['enabled'])
        r = analyze(worlds, requires=requires, observed=dict(seen='ok'))
        self.assertEqual((r['status'], r['ranked']), ('blocked', []))
        r = analyze(worlds, dict(enabled='yes'), requires)
        self.assertEqual([q['question'] for q in r['ranked']], ['channel'])
        self.assertEqual(analyze(worlds, dict(enabled='no'), requires)['status'], 'review')
        self.assertEqual(analyze(worlds, dict(channel='mail'), requires)['status'], 'blocked')
        self.assertEqual(analyze(worlds, dict(channel='mail', enabled='no'), requires)['status'], 'conflict')

    def test_conflict_precedes_missing_dependency(self):
        worlds = dict(a=world('send', P='yes', Q='yes', R='yes'),
                      b=world('save', P='no', Q='yes'))
        for order in ('PQ','QP'):
            parents = {name:['yes'] for name in order}
            report = analyze(worlds, dict(P='no', R='yes'), dict(R=parents))
            self.assertEqual(report['status'], 'conflict')

    def test_fail_closed(self):
        worlds = dict(a=world('send', who='a', when='early'), b=world('save', who='b', when='late'))
        for status, r in [
                ('revise', analyze(worlds, dict(who='other'))),
                ('conflict', analyze(worlds, dict(who='a', when='late'))),
                ('conflict', analyze(worlds, observed=dict(seen='missing'))),
                ('unknown', analyze(worlds, observed=dict(missing='ok'))),
                ('unknown', analyze(dict(worlds, c=world('stop', who='c')))),
                ('unknown', analyze(dict(worlds, c=dict(answers={}, effects=dict(later='stop'))))),
                ('unknown', analyze(worlds, requires=dict(who=dict(when=['late']), when=dict(who=['a'])))),
                ('unknown', analyze({}))]:
            with self.subTest(result=r):
                self.assertEqual((r['status'], r['ranked']), (status, []))
                self.assertTrue(r['reason'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
