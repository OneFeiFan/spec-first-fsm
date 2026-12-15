"""Independent tiny-domain oracles for partial observations, decisions and evidence."""
from itertools import combinations, product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from attribute_explore import solve, evidence_page, page
from contrast import read
from premises import Budget, Limit


def reference():
    # Independent set semantics: (leader, badge, key), without reusing table generation.
    all_cases = set(product((False, True), repeat=3))
    clauses = set()
    for pattern in product((None, False, True), repeat=3):
        if None not in pattern:
            continue
        clauses.add(frozenset(c for c in all_cases if all(
            x == y or y is None for x, y in zip(c, pattern))))
    clauses.add(frozenset())
    result = set()
    for a, b in combinations(clauses, 2):
        accepted = a | b
        if (0, 0, 0) in accepted or not {(1, 1, 1), (1, 1, 0)} <= accepted:
            continue
        if {(0, 1, 0), (0, 1, 1)} & accepted:
            result.add(accepted)
    return result


class PartialRecords(unittest.TestCase):
    def setUp(self):
        self.m = read(ROOT / 'assets/induction/choir.json')

    def law(self, rid, where, post):
        text = '教学演练条件' + rid
        self.m['source'] += text + '。'
        self.m['rules'].append(dict(id=rid, quote=text, when=where, then=post))

    def test_unrestricted_missing_bit(self):
        r = solve(self.m, Budget())
        actual = set()
        rows = [tuple(k in ctx for k in ('leader', 'badge', 'key')) for ctx in r['contexts']]
        for w in r['worlds']:
            accepted = frozenset(row for row, ok in zip(rows, w['decisions']) if ok)
            actual.add(accepted)
            self.assertIn(rows[w['witness']['qiu']], accepted)
        self.assertEqual(actual, reference())
        self.assertEqual(len(actual), 15)
        self.assertEqual(r['records']['qiu']['unknown'], ['key'])
        self.assertEqual(r['case']['kind'], 'policy')
        self.assertEqual(r['questions'][0]['split'], [9, 6])
        hypothesis, = r['implications']['candidates']
        self.assertEqual(hypothesis['when'], {'badge': True})
        routes, = r['evidence']
        self.assertEqual(routes['settles'], 1)
        observed = []
        for key in (False, True):
            worlds = [v for v in actual if (0, 1, key) in v]
            observed.append((len(worlds), {((0, 1, False) in v) for v in worlds}))
        self.assertEqual([(s['remaining'], set(s['outcomes'])) for s in routes['branches']], observed)
        self.assertGreater(sum(n for n, _ in observed), len(actual))
        self.assertIn('查不到', evidence_page(self.m, r))
        self.assertFalse(r['frozen'] or r['adopted'])

    def test_missing_current_fact(self):
        self.m['case']['known'].pop('key')
        self.m['case']['quote'] = '普通团员小齐带了工牌'
        mixed = solve(self.m, Budget())
        self.assertEqual(mixed['case']['kind'], 'mixed')
        self.assertEqual(mixed['case']['minimum_fact_sets'], [['key']])
        self.law('must', {'leader': False, 'key': False}, False)
        self.law('enough', {'key': True}, True)
        now = solve(self.m, Budget())
        self.assertEqual(now['case']['kind'], 'facts')
        self.assertIn('钥匙', page(self.m, now))
        self.assertEqual(now['records']['qiu']['model_only'], {'key': True})
        self.assertEqual(now['questions'], [])

    def test_same_facts_match(self):
        m = self.m
        m['records'][0]['known']['key'] = False
        m['records'][0]['quote'] = '小邱也明确没带钥匙'
        m['source'] += m['records'][0]['quote'] + '。'
        r = solve(m, Budget())
        self.assertEqual(r['case']['kind'], 'same')
        self.assertEqual(r['case']['possible'], [True])
        self.assertFalse(r['questions'] or r['evidence'])
        self.assertFalse(r['adopted'])

    def test_grammar_does_not_create_its_own_support(self):
        m = dict(source='教学判例。', attributes={k: [k, '非' + k] for k in 'abcd'},
                 ask=dict(anchor='判例', question='准吗？', yes='允许', no='拒绝'),
                 rules=[], records=[dict(id='u', quote='判例', known={}, outcome=True)],
                 case=dict(quote='判例', known={}))
        for s in ('0000', '0011', '0101', '0110'):
            values = dict(zip('abcd', (x == '1' for x in s)))
            m['records'].append(dict(id=s, quote='判例', known=values, outcome=False))
        for width, total, inferred in ((2, 7, {'a': True}), (3, 23, {})):
            r = solve(m, Budget(), width=width, branches=1)
            self.assertEqual(len(r['worlds']), total)
            self.assertEqual(r['records']['u']['model_only'], inferred)
            self.assertFalse(any('u' in x['support'] and x['when']
                                 for x in r['implications']['candidates']))

    def test_forbidden_is_not_impossible(self):
        query = self.m['case']['known']
        self.law('ban', query, False)
        self.law('filter', query, None)
        r = solve(self.m, Budget())
        self.assertEqual(r['case']['kind'], 'impossible')
        self.assertEqual(r['audit']['vacuous'], ['ban'])
        self.law('opposite', query, True)
        r = solve(self.m, Budget())
        self.assertEqual(r['audit']['collisions'][0]['excluded_by'], ['filter'])
        self.m['rules'].pop(-2)
        self.assertEqual(solve(self.m, Budget())['status'], 'revise')

    def test_no_bogus_closure(self):
        self.law('deny', {'badge': True, 'leader': False}, False)
        self.assertEqual(solve(self.m, Budget())['status'], 'revise')

    def test_reject_typing_and_budget(self):
        with self.assertRaises(Limit):
            solve(self.m, Budget(work=6))
        self.m['records'][0]['known']['key'] = None
        with self.assertRaises(ValueError):
            solve(self.m, Budget())

    def test_prefer_local_facts_and_show_actual_witness(self):
        m = dict(source='条件甲可以申请。旧件获准。本次办理。',
                 attributes={'a': ['是甲', '非甲']},
                 ask=dict(anchor='申请', question='申请能过吗？', yes='允许', no='拒绝'),
                 rules=[], records=[dict(id='prior', quote='旧件获准', known={}, outcome=True)],
                 case=dict(quote='本次办理', known={'a': True}))
        r = solve(m, Budget())
        worlds = {w['id']: w for w in r['worlds']}
        for branch in r['evidence'][0]['branches']:
            for outcome, example in branch['witnesses'].items():
                w = worlds[example['world']]
                i = example['record_index']
                self.assertEqual('a' in r['contexts'][i], branch['value'])
                self.assertTrue(w['decisions'][i])
                self.assertEqual(str(w['decisions'][example['case_index']]), outcome)
        m['attributes']['b'] = ['乙', '非乙']
        m['records'][0]['known']['a'] = True
        m['case']['known']['a'] = False
        m['rules'] = [dict(id=str(x), quote='条件甲', when=dict(a=False, b=x), then=x)
                      for x in (True, False)]
        for expected in ['facts', 'same', 'impossible']:
            r = solve(m, Budget())
            self.assertEqual(r['case']['kind'], expected)
            self.assertFalse(r['evidence'])
            self.assertIn('未筛选旧记录', evidence_page(m, r))
            if expected == 'facts':
                m['case']['known']['b'] = True
            else:
                m['rules'].append(dict(id='ban', quote='条件甲', when=dict(a=False), then=None))


if __name__ == '__main__':
    unittest.main(verbosity=2)
