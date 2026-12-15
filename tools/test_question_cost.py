"""Finite checks against an independent two-test oracle and the former count ordering."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from premises import Budget
from question_cost import after_reply, select


def table(outcomes, **rows):
    worlds = dict(zip('abcd', outcomes))
    return dict(worlds=worlds, questions={
        q: dict(replies={w: list(a) for w, a in zip(worlds, answers)}) for q, answers in rows.items()})


def two_test_oracle(answers):
    # Expand complete possible transcripts for logical consistency only.
    # An ambiguous first reply needs the other test. Check each order directly.
    traces = [(outcome, a, b) for i, outcome in enumerate('XXY')
              for a, b in product(answers[i], answers[3 + i])]
    by_pair = {}
    for outcome, a, b in traces:
        if by_pair.setdefault((a, b), outcome) != outcome:
            return None
    costs = []
    for index, first in [(1, 1), (2, 2)]:
        by_first = {}
        needs_other = any(by_first.setdefault(t[index], t[0]) != t[0] for t in traces)
        costs.append(3 if needs_other else first)
    return min(costs)


def deterministic_run(m, count_order):
    """Equal risk, unique binary splits. Re-evaluate until the visible class is known."""
    result = {}
    for target in m['worlds']:
        state = deepcopy(m)
        total, path = 0, []
        while len(set(state['worlds'].values())) > 1:
            if count_order:
                # reconcile.py initially used (-risk, -min(yes, no), id).
                def balance(q):
                    replies = state['questions'][q]['replies'].values()
                    yes = sum(a[0] == next(iter(replies))[0] for a in replies)
                    return -min(yes, len(replies) - yes), q
                q = min(state['questions'], key=balance)
            else:
                q = select(state)['next']
            assert q and q not in path
            path.append(q)
            item = state['questions'][q]
            total += item['cost']
            answer = item['replies'][target]
            keep = {w for w, a in item['replies'].items() if a == answer}
            state['worlds'] = {w: v for w, v in state['worlds'].items() if w in keep}
            for t in state['questions'].values():
                t['replies'] = {w: a for w, a in t['replies'].items() if w in keep}
        result[target] = (path, total)
    return result


class QuestionCost(unittest.TestCase):
    def setUp(self):
        self.m = read(ROOT / 'assets/question-cost/custody.json')

    def replay(self, m, report):
        policy = report['policy']

        def walk(node_id, worlds, asked):
            node = policy[node_id]
            self.assertEqual(set(node['worlds']), worlds)
            outcomes = {m['worlds'][w] for w in worlds}
            self.assertEqual(set(node['outcomes']), outcomes)
            q = node['next']
            if len(outcomes) == 1:
                self.assertIsNone(q)
                self.assertEqual(node['worst_cost'], 0)
                return 0
            self.assertNotIn(q, asked)
            item = m['questions'][q]
            self.assertFalse(item.get('deferred'))
            replies = item['replies']
            self.assertEqual(set(node['after']), {a for w in worlds for a in replies[w]})
            cost = item.get('cost', 1) + max(
                walk(child, {w for w in worlds if answer in replies[w]}, asked | {q})
                for answer, child in node['after'].items())
            self.assertEqual(cost, node['worst_cost'])
            return cost

        self.assertEqual(walk('0', set(m['worlds']), set()), report['worst_cost'])

    def test_three_first_questions(self):
        old = deterministic_run(self.m, True)
        one = deterministic_run(self.m, False)
        exact = select(self.m, mode='exact')
        self.assertEqual(old['signed'], (['dispatch', 'receipt'], 8))
        self.assertEqual(one['signed'], (['counter', 'receipt'], 5))
        self.assertEqual((max(v for _, v in old.values()), max(v for _, v in one.values())), (8, 5))
        self.assertEqual((exact['next'], exact['worst_cost']), ('receipt', 4))
        self.assertEqual([(r['id'], r['cut']) for r in exact['ranking']],
                         [('counter', 1), ('receipt', 3), ('dispatch', 2)])
        self.replay(self.m, exact)

    def test_all_two_test_tables(self):
        for values in product(('0', '1', '01'), repeat=6):
            m = table('XXY', x=values[:3], y=values[3:])
            m['cost_basis'] = '合成表，x 和 y 分别查一份、两份材料'
            m['questions']['x']['cost'] = 1
            m['questions']['y']['cost'] = 2
            expected = two_test_oracle(values)
            actual = select(m, mode='exact')
            self.assertEqual(actual['status'], 'blocked' if expected is None else 'ask', values)
            self.assertEqual(actual['worst_cost'], expected, values)
            if expected is not None:
                self.replay(m, actual)

    def test_adaptive_policy(self):
        m = table('ABCD', group='0011', left='1000', right='0001')
        result = select(m, mode='exact')
        self.assertEqual((result['next'], result['worst_cost'], result['metric']), ('group', 2, 'questions'))
        children = result['policy']['0']['after']
        self.assertEqual({k: result['policy'][i]['next'] for k, i in children.items()},
                         {'0': 'left', '1': 'right'})
        self.replay(m, result)

    def test_alias_and_terminal(self):
        m = self.m
        before = select(m)
        m['worlds']['extra'] = m['worlds']['counter']
        for q in m['questions'].values():
            q['replies']['extra'] = q['replies']['counter'] * 2
        self.assertEqual(select(m), before)
        m['worlds']['signed'] = m['worlds']['counter']
        same = select(m, mode='exact')
        self.assertEqual((same['status'], same['next'], same['worst_cost']), ('same', None, 0))
        self.assertFalse(same['adopted'] or same['frozen'])

    def test_overlap_and_new_reply(self):
        m = table('XXY', x=['0', '01', '1'])
        info = select(m)
        row, = info['ranking']
        self.assertEqual((info['profiles'], info['pairs'], row['cut']), (3, 2, 1))
        self.assertEqual([v['profiles'] for v in row['branches'].values()], [2, 2])
        exact = select(m, mode='exact')
        self.assertEqual((exact['status'], exact['next']), ('blocked', None))
        self.assertEqual(exact['obstruction']['pair'], ['b', 'c'])
        self.assertEqual(exact['obstruction']['shared'], {'x': '1'})
        narrowed = after_reply(m, 'x', '1')['model']
        self.assertEqual(set(narrowed['worlds']), {'b', 'c'})
        self.assertEqual(after_reply(narrowed, 'x', '0')['status'], 'review')
        self.assertEqual(after_reply(m, 'x', '其他政策')['status'], 'review')
        self.assertEqual(after_reply(m, 'x', None)['status'], 'review')
        self.assertEqual(len(m['worlds']), 3)

    def test_deferred_rephrasing_and_joint_disclosure(self):
        m = table('ABCD', x='0011', y='0101', xor='0110', alias='1100')
        for q in ('x', 'y'):
            m['questions'][q]['deferred'] = True
        result = select(m)
        self.assertEqual(result['protected'], ['alias', 'xor'])
        self.assertEqual((result['status'], result['next']), ('blocked', None))
        self.assertEqual(after_reply(m, 'alias', '1')['status'], 'review')

    def test_second_question_would_reveal_the_parked_reply(self):
        m = table('ABCD', x='0011', y='0101', xor='0110')
        m['questions']['xor']['deferred'] = True
        self.assertEqual(select(m)['next'], 'x')
        narrowed = after_reply(m, 'x', '0')['model']
        self.assertEqual(select(narrowed)['protected'], ['y'])
        exact = select(m, mode='exact')
        self.assertEqual((exact['status'], exact['next']), ('blocked', None))
        self.assertTrue(exact['obstruction']['path'])

    def test_renamed_overlap_is_still_parked(self):
        # Any single answer preserves every parked value, but x is a direct repeat.
        m = table('ABC', held=['01', '12', '02'], x=['ab', 'bc', 'ac'])
        m['questions']['held']['deferred'] = True
        report = select(m)
        self.assertEqual((report['status'], report['protected']), ('blocked', ['x']))

    def test_cap_limit_and_bad_inputs(self):
        for r in (select(self.m, Budget(work=2)), select(self.m, max_cost=0),
                  select(self.m, mode='exact', max_cost=3), after_reply(self.m, 'counter', '柜台登记', Budget(1))):
            self.assertEqual((r['status'], r['next'], r['policy']), ('unknown', None, {}))
        for field, value in [('cost', 0), ('cost', True), ('risk', 4), ('risk', 2),
                             ('replies', {}), ('deferred', 'false')]:
            m = deepcopy(self.m)
            m['questions']['counter'][field] = value
            with self.assertRaises(ValueError):
                select(m)
        self.m.pop('cost_basis')
        with self.assertRaises(ValueError):
            select(self.m)

    def test_risk_breaks_ties_only(self):
        m = table('XY', x='01', y='10')
        m['questions']['x']['risk'], m['questions']['y']['risk'] = 1, 3
        self.assertEqual(select(m)['next'], 'y')
        m['cost_basis'] = '合成整数精度对照'
        m['questions']['x']['cost'], m['questions']['y']['cost'] = 2**54, 2**54 + 1
        self.assertEqual(select(m)['next'], 'x')


if __name__ == '__main__':
    unittest.main(verbosity=2)
