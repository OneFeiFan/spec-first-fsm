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

    def test_narrow_language_not_business_policy(self):
        # With small enough grammar there is no evidence of a dispute.
        m = self.m
        m['records'][0]['known']['key'] = False
        m['records'][0]['quote'] = '小邱也明确没带钥匙'
        m['source'] += m['records'][0]['quote'] + '。'
        r = solve(m, Budget())
        self.assertEqual(r['case']['kind'], 'same')
        self.assertEqual(r['case']['possible'], [True])
        self.assertFalse(r['questions'] or r['evidence'])
        self.assertFalse(r['adopted'])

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


if __name__ == '__main__':
    unittest.main(verbosity=2)
