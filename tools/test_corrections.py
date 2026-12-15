"""Offline checks of the new correction solver. No application, network, or stress load."""
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from correction_sets import diagnose, enumerate_corrections
from premises import Budget
from reconcile import reconcile
from spec_only import digest


def subsets(keys):
    return [frozenset(v) for n in range(len(keys) + 1) for v in combinations(keys, n)]


class SearchTests(unittest.TestCase):
    def test_every_three_item_monotone_predicate(self):
        # All truth tables on three optional hypotheses. A reference check
        # compares each row against every subset, without conflict extraction.
        costs = {'a': 5, 'b': 1, 'c': 1}
        scopes = subsets(costs)
        count = 0
        for flags in product((False, True), repeat=len(scopes)):
            sat = dict(zip(scopes, flags))
            if any(not sat[x] and sat[y] for x in scopes for y in scopes if x < y):
                continue
            count += 1
            result = enumerate_corrections(costs, lambda keys: (sat[keys], sorted(keys)), Budget())
            self.assertTrue(result['complete'])
            if not sat[frozenset()]:
                self.assertEqual(result['status'], 'conflict')
                continue
            if sat[frozenset(costs)]:
                self.assertEqual(result['status'], 'consistent')
                self.assertEqual(result['repairs'], [])
                continue
            self.assertEqual(result['status'], 'repairs')
            expected = [sorted(set(costs) - x) for x in scopes if sat[x] and
                        not any(sat[y] for y in scopes if x < y)]
            expected.sort(key=lambda x: (sum(costs[k] for k in x), len(x), x))
            self.assertEqual([r['drop'] for r in result['repairs']], expected)
            mus = {x for x in scopes if not sat[x] and all(sat[y] for y in scopes if y < x)}
            self.assertEqual({frozenset(r['kept']) for r in result['cores']}, mus)
            for r in result['repairs']:
                self.assertEqual(sorted(r['restore_conflicts']), r['drop'])
                self.assertEqual(r['witness'], sorted(set(costs) - set(r['drop'])))
        self.assertEqual(count, 20)

    def test_cutoffs_and_missing_evidence(self):
        costs = {'high': 3, 'low': 1}
        def oracle(kept):
            return len(kept) < 2, sorted(kept)

        top = enumerate_corrections(costs, oracle, Budget(), limit=1)
        self.assertEqual((top['status'], top['complete']), ('partial', False))
        self.assertEqual([r['drop'] for r in top['repairs']], [['low']])
        unknown = enumerate_corrections(costs, lambda _: (None, 'no proof'), Budget())
        self.assertEqual((unknown['status'], unknown['reason']), ('unknown', 'no proof'))
        def stop(_):
            raise TimeoutError('expired')
        self.assertEqual(enumerate_corrections(costs, stop, Budget())['status'], 'unknown')
        for invalid in [0, True, -2, 1.5]:
            with self.assertRaises(ValueError):
                enumerate_corrections({'A': invalid}, oracle, Budget())

    def test_interrupted_after_verified_repair(self):
        # The last branch has a second overlap not visited by the cheapest leaf.
        costs = {'a': 1, 'b': 5, 'c': 5}
        def oracle(kept):
            if kept == frozenset({'a', 'b'}):
                return None, 'unverified'
            return not ('a' in kept and ('b' in kept or 'c' in kept)), sorted(kept)

        out = enumerate_corrections(costs, oracle, Budget())
        self.assertEqual((out['status'], out['complete']), ('partial', False))
        self.assertEqual([r['drop'] for r in out['repairs']], [['a']])


class ModelTests(unittest.TestCase):
    def setUp(self):
        where = ROOT / 'assets/corrections'
        self.m = read(where / 'show.json')
        self.c = read(where / 'cost.json')

    def run_model(self, **kw):
        self.c['model_digest'] = digest(self.m)
        return diagnose(self.m, self.c, Budget(), **kw)

    def add(self, key, status, test, text, replaces=()):
        self.m['data']['turns'].append(dict(id=key, question='提出补充', reply=text))
        self.m['rules'].append(dict(id=key, status=status, test=test,
                                     basis=[dict(turn=key, quote=text)], replaces=list(replaces)))

    def test_demo_witness_and_cost(self):
        out = diagnose(self.m, self.c, Budget())
        self.assertEqual([(r['drop'], r['cost']) for r in out['repairs']],
                         [(['badge', 'subtitle'], 3), (['live'], 5)])
        self.assertFalse(out['adopted'] or out['frozen'])
        for r in out['repairs']:
            samples = r['witness']['examples']
            self.assertEqual({x['score'] for x in samples}, {False, True})
            for x in samples:
                self.assertFalse(x['public'] and (x['title'] or x['crest']))
                self.assertEqual(x['public'], 'live' not in r['drop'])
                self.assertEqual(x['title'], 'subtitle' not in r['drop'])
                self.assertEqual(x['crest'], 'badge' not in r['drop'])

    def test_locked_and_given_conflicts(self):
        self.c['mutable'] = {}
        out = self.run_model()
        self.assertEqual(out['status'], 'conflict')
        self.assertEqual(out['conflict_reason']['kind'], 'locked_conflict')
        self.assertIn('live', out['conflict_reason']['locked_core'])
        self.assertEqual(out['repairs'], [])
        self.add('on', 'given', '$public', '必须公开直播')
        self.add('off', 'given', ['not', '$public'], '不允许公开直播')
        out = self.run_model()
        self.assertEqual(out['conflict_reason'], dict(kind='given_conflict', given_core=['off', 'on']))
        self.assertEqual(out['repairs'], [])

    def test_deferral_protects_joint_choices(self):
        # Both score values and both time values stay possible separately under
        # equality. Two *joint* combinations would nevertheless be eliminated.
        self.m['axes']['time'] = '显示计时'
        self.add('later', 'defer', '$time', '计时先不定')
        self.add('link', 'interpretation', ['iff', '$time', '$score'], '试试把两处设置绑在一起')
        self.c['mutable']['link'] = dict(cost=2, say='同时开关计时和分数')
        out = self.run_model()
        self.assertEqual(out['preserved_projections'], 4)
        self.assertEqual(out['status'], 'repairs')
        self.assertTrue(all('link' in row['drop'] for row in out['repairs']))
        self.assertTrue(all(row['witness']['samples_truncated'] for row in out['repairs']))

    def test_source_scope_and_uncertainty(self):
        for key in ('pending', 'anonymous'):
            self.c['mutable'][key] = dict(cost=1, say='不允许的调整')
            with self.assertRaises(ValueError):
                self.run_model()
            self.c['mutable'].pop(key)
        self.add('narrow', 'given', '$public', '改为公开直播', ['anonymous'])
        with self.assertRaisesRegex(ValueError, '一部分'):
            self.run_model()
        self.m['rules'][-1]['replaces'] = []
        self.m['data']['turns'][-1]['reply'] = '可能改为公开直播吧'
        with self.assertRaisesRegex(ValueError, '未定'):
            self.run_model()

    def test_replacement_history_and_unchanged_catalog(self):
        before = reconcile(self.m, Budget())
        before['seal'] = digest(before)
        previous = deepcopy(before)
        self.add('cancel', 'withdraw', '$public', '撤回开启公开直播这个想法', ['live'])
        with self.assertRaisesRegex(ValueError, '摘要'):
            diagnose(self.m, self.c, Budget(), previous=previous)
        with self.assertRaisesRegex(ValueError, '当前有效'):
            self.run_model(previous=previous)
        self.c['mutable'].pop('live')
        out = self.run_model(previous=previous)
        self.assertEqual(out['status'], 'consistent')
        self.assertEqual(out['replaced'], {'live': 'cancel'})
        self.assertEqual(out['previous'], previous['seal'])
        self.m['data']['opening'] += '我又补了一句话。'
        with self.assertRaisesRegex(ValueError, '改写原话'):
            self.run_model(previous=previous)

    def test_budget_not_a_conflict(self):
        out = diagnose(self.m, self.c, Budget(work=1))
        self.assertEqual((out['status'], out['complete'], out['repairs']), ('unknown', False, []))


if __name__ == '__main__':
    unittest.main()
