"""Check the evidence used by the conjunction learner and its scene."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from premises import Budget, learn, page, replay, solve
from spec_only import digest


def model():
    return dict(
        source='领证后能入场。没证可能不能入场。',
        facts={'x': '持证'}, initial=[],
        actions=dict(issue=dict(text='领证', anchor='领证', set=['x'], clear=[], fixed=True),
                     go=dict(text='入场', anchor='入场', set=[], clear=[])),
        examples=[dict(id='yes', quote='领证后能入场', trace=['issue', 'go'], allow=True, status='given'),
                  dict(id='guess', quote='不能入场', trace=['go'], allow=False, status='assumed')])


class PremiseScope(unittest.TestCase):
    def test_assumption_cannot_settle_the_question(self):
        m = model()
        original = digest(m)
        r = solve(m, Budget())
        self.assertEqual(original, r['input'])
        self.assertEqual(original, digest(m))
        self.assertEqual((r['given'], r['assumptions']), (['yes'], ['guess']))
        self.assertEqual(r['guards']['go']['forced_by_examples'], [])
        self.assertEqual(r['guards']['go']['no'], [])
        self.assertEqual(learn(m, Budget())[2]['go'], [])
        question, = r['queries']
        self.assertEqual(question['steps'], ['go'])
        pair, = question['differences']
        for key, answer in [('allow_guard', True), ('deny_guard', False)]:
            self.assertTrue(all(step['allow'] for step in replay(m, pair[key], ['issue', 'go'])))
            self.assertEqual(replay(m, pair[key], ['go'])[-1]['allow'], answer)
        extra = r['with_assumptions']
        self.assertEqual(extra['guards']['go']['forced_by_examples'], ['x'])
        self.assertEqual(extra['queries'], [])
        self.assertIn('“入场”还能办吗', page(m, r))

    def test_conflicting_guess_is_local_to_comparison(self):
        m = model()
        m['examples'][1]['trace'] = ['issue', 'go']
        r = solve(m, Budget())
        self.assertEqual((r['status'], r['issues']), ('conditional', []))
        self.assertEqual(r['queries'][0]['steps'], ['go'])
        extra = r['with_assumptions']
        self.assertEqual(extra['status'], 'needs_revision')
        self.assertEqual(extra['issues'][0]['negative'][0]['example'], 'guess')
        self.assertIn('核对假设', page(m, r))

    def test_no_given_positive(self):
        m = model()
        m['examples'] = [dict(m['examples'][0], status='assumed')]
        r = solve(m, Budget())
        self.assertEqual((r['given'], r['status']), ([], 'needs_revision'))
        self.assertNotIn('guards', r)
        self.assertEqual(r['with_assumptions']['queries'][0]['steps'], ['go'])
        scene = page(m, r)
        self.assertIn('仅在假设样例成立时有效', scene)
        self.assertIn('“入场”还能办吗', scene)

    def test_given_rejection_does_not_supply_a_positive(self):
        m = model()
        m['source'] = '领证后能入场。没证不能入场。'
        m['examples'][0]['status'] = 'assumed'
        m['examples'][1]['status'] = 'given'
        r = solve(m, Budget())
        issue, = r['issues']
        self.assertIn('没有正例', issue['reason'])
        self.assertEqual(r['with_assumptions']['guards']['go']['forced_by_examples'], ['x'])
        self.assertIn('缺少已知正例', page(m, r))

    def test_given_quote_includes_surrounding_clause(self):
        for clause in ('没证可能不能入场。', '没证不能入场？', '没证不能入场。没证不能入场吗？'):
            m = model()
            m['source'] = '领证后能入场。' + clause
            m['examples'][1]['status'] = 'given'
            with self.subTest(clause=clause), self.assertRaisesRegex(ValueError, '不能当作已知结果'):
                solve(m, Budget())

    def test_comparison_does_not_erase_a_completed_search_on_limit(self):
        m = model()
        budget = Budget()
        baseline = solve(dict(m, examples=m['examples'][:1]), budget)
        self.assertNotIn('with_assumptions', baseline)
        r = solve(m, Budget(work=budget.used))
        self.assertEqual(r['queries'], baseline['queries'])
        self.assertEqual(r['with_assumptions']['status'], 'unknown')
        self.assertIn('尚未算完', page(m, r))


if __name__ == '__main__':
    unittest.main()
