"""Small finite checks of missing-record policies using complete transcripts."""
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from missing_strategy import select
from premises import Budget


def table(outcomes, **rows):
    worlds = dict(zip('abcd', outcomes))
    return dict(worlds=worlds, questions={
        q: dict(replies={w: list(a) for w, a in zip(worlds, answers)}) for q, answers in rows.items()})


def transcripts(m, fallible, failures):
    """Unrestricted tiny tables only. Fix all misses and all replies upfront."""
    questions = m['questions']
    for w in m['worlds']:
        for count in range(min(len(fallible), failures) + 1):
            for lost in combinations(fallible, count):
                columns = [[None] if q in lost else t['replies'][w] for q, t in questions.items()]
                for answers in product(*columns):
                    yield w, dict(zip(questions, answers))


def groups(traces, q):
    by_answer = {}
    for w, row in traces:
        by_answer.setdefault(row[q], []).append((w, row))
    return by_answer


def affordable(m, traces, available, amount):
    if len({m['worlds'][w] for w, _ in traces}) == 1:
        return True
    for q in available:
        left = amount - m['questions'][q]['cost']
        if left >= 0 and all(affordable(m, rows, available - {q}, left)
                             for rows in groups(traces, q).values()):
            return True
    return False


class MissingStrategy(unittest.TestCase):
    def test_transcripts_and_minimum(self):
        m = table('ABC', probe=[['missing'], ['missing', '1'], ['1']], a='011', b='010', c='001')
        m['cost_basis'] = '合成表，查阅册数'
        for q, t in m['questions'].items():
            t['cost'] = 1 if q == 'probe' else 3
        before = deepcopy(m)
        ids = list(m['questions'])
        traces = list(transcripts(m, ids, 1))
        self.assertFalse(affordable(m, traces, set(ids), 6))
        result = select(m, fallible=ids, max_cost=7)
        self.assertEqual((result['status'], result['next'], result['worst_cost']), ('ask', 'probe', 7))
        self.assertEqual(m, before)
        policy = result['policy']
        self.assertNotEqual(policy['0']['after']['missing'], policy['0']['missing'])

        def replay(i, rows, asked):
            node = policy[i]
            self.assertEqual(node['worlds'], sorted({w for w, _ in rows}))
            outcomes = sorted({m['worlds'][w] for w, _ in rows})
            self.assertEqual(node['outcomes'], outcomes)
            q = node['next']
            if len(outcomes) == 1:
                self.assertEqual((q, node['after'], node['missing'], node['worst_cost']), (None, {}, None, 0))
                return 0
            self.assertNotIn(q, asked)
            branches = node['after'].copy()
            if node['missing'] is not None:
                branches[None] = node['missing']
            children = groups(rows, q)
            self.assertEqual(branches.keys(), children.keys())
            total = m['questions'][q]['cost'] + max(
                replay(branches[a], child, asked | {q}) for a, child in children.items())
            self.assertEqual(node['worst_cost'], total)
            return total

        self.assertEqual(replay('0', traces, set()), 7)
        capped = select(m, fallible=ids, max_cost=6)
        self.assertEqual((capped['status'], capped['minimum_required'], capped['policy']), ('unknown', 7, {}))

    def test_failure_count_and_no_retry(self):
        m = table('AB', x='01', y='01', z='01')
        ids = list(m['questions'])
        for n in (0, 1, 2):
            report = select(m, fallible=ids, failures=n)
            self.assertEqual(report['worst_cost'], 1 + n)
        blocked = select(m, fallible=ids, failures=3)
        self.assertEqual((blocked['status'], blocked['next'], blocked['policy']), ('blocked', None, {}))
        self.assertCountEqual(blocked['obstruction']['path'], [[q, None] for q in ids])
        self.assertEqual(select(m, fallible=['x', 'y'])['next'], 'z')
        self.assertIsNone(select(m, fallible=[])['policy']['0']['missing'])

    def test_preconditions_and_joint_deferral(self):
        m = table('ABCD', initial='0011', left='1000', right='0001')
        m['questions']['left']['domains'] = [['a', 'b']]
        m['questions']['right']['one_per'] = dict(zip('abcd', 'xyyx'))
        r = select(m, fallible=['initial'])
        self.assertEqual((r['status'], r['obstruction']['unavailable']), ('blocked', ['left', 'right']))
        self.assertEqual(r['obstruction']['path'], [['initial', None]])
        self.assertEqual(select(m, fallible=[])['worst_cost'], 2)
        m = table('ABCD', x='0011', y='0101', xor='0110')
        for q in ('x', 'y'):
            m['questions'][q]['deferred'] = True
        r = select(m, fallible=['xor'])
        self.assertEqual((r['status'], r['protected']), ('blocked', ['xor']))

    def test_limits_and_validation(self):
        m = table('AB', x='01')
        for r in (select(m, fallible=[], max_cost=0), select(m, Budget(1), fallible=['x'])):
            self.assertEqual((r['status'], r['next'], r['policy']), ('unknown', None, {}))
        for bad in ('x', ['?'], ['x', 'x'], [None]):
            with self.assertRaises(ValueError):
                select(m, fallible=bad)
        for bad in (False, -1, 1.5):
            with self.assertRaises(ValueError):
                select(m, fallible=[], failures=bad)
        r = select(table('AA', x='01'), fallible=['x'], max_cost=0)
        self.assertEqual((r['status'], r['next'], r['worst_cost']), ('same', None, 0))


if __name__ == '__main__':
    unittest.main(verbosity=2)
