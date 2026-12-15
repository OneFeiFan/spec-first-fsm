"""Small independent truth-table and closure checks for newly learned rules."""
import copy
import itertools
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from finite_rules import basis, entail, learn, predicate
from learn_rules import solve, page, replay
from premises import Budget, Limit
from spec_only import compile_pred


def assignments(names):
    return [frozenset(k for k, x in zip(names, b) if x)
            for b in itertools.product((False, True), repeat=len(names))]


def expected(rows, keys, width, branches):
    """Different syntax: partial value patterns, union as set operations."""
    table = set()
    for values in itertools.product((0, 1, None), repeat=len(keys)):
        pattern = {k: v for k, v in zip(keys, values) if v is not None}
        if len(pattern) <= width:
            table.add(frozenset(i for i, row in enumerate(rows)
                                if all((k in row) == value for k, value in pattern.items())))
    return {frozenset.union(frozenset(), *parts) for n in range(branches + 1)
            for parts in itertools.combinations(table, n)}


def semantics(guards, rows, fields):
    result = set()
    domain = {'$': {f: [False, True] for f in fields}}
    for rule in guards.values():
        run = compile_pred(predicate(rule), domain, '$')
        result.add(frozenset(i for i, row in enumerate(rows) if run({k: k in row for k in fields})))
    return result


class FiniteTheory(unittest.TestCase):
    def test_closure(self):
        keys = ['a', 'b', 'c']
        rows = assignments(keys)
        for objects in (rows, [], rows[2:6], [rows[1], rows[1], rows[2]], rows[::2]):
            rules = basis(objects, keys, Budget())
            implications = [(set(r['when']), set(r['add'])) for r in rules]
            for x in rows:
                supporting = [set(r) for r in objects if x <= r]
                intended = set(keys).intersection(*supporting)
                self.assertEqual(entail(x, implications, Budget())[0], intended)
            # Removing any basis rule loses its own implication.
            for i, (given, learned) in enumerate(implications):
                known, _ = entail(given, implications[:i] + implications[i + 1:], Budget())
                self.assertFalse(learned <= known)
                self.assertEqual(rules[i]['vacuous'], not any(given <= r for r in objects))

    def test_truth_tables(self):
        fields = ['a', 'b', 'c']
        rows = assignments(fields)
        for width, branches in [(1, 1), (2, 2), (1, 3)]:
            complete = expected(rows, fields, width, branches)
            for positive, negative in [(set(), set()), ({0, 7}, {4}), ({6}, {6}), ({5}, {0, 1, 4})]:
                guards = learn(rows, fields, positive, negative,
                               width=width, branches=branches, budget=Budget())
                self.assertEqual(semantics(guards, rows, fields),
                                 {v for v in complete if v >= positive and not v & negative})


class ReadingGroup(unittest.TestCase):
    def setUp(self):
        self.m = read(ROOT / 'assets/induction/reading.json')

    def test_disjunction(self):
        self.assertEqual(solve(self.m, Budget(), branches=1)['status'], 'revise')
        r = solve(self.m, Budget())
        self.assertEqual(len(r['worlds']), 4)
        rules = {w['id']: w['rule'] for w in r['worlds']}
        for w in r['worlds']:
            for e in self.m['examples']:
                trail = replay(self.m, 'edit', w['rule'], e['trace'])
                self.assertTrue(all(step['allow'] for step in trail[:-1]))
                self.assertEqual(trail[-1]['allow'], e['allow'])
        self.assertEqual(r['questions'][0]['steps'], ['issue', 'edit'])
        self.assertEqual(len(r['questions']), 2)
        for q in r['questions']:
            for field, side, yes in [('allow_trace', 'yes', True), ('deny_trace', 'no', False)]:
                trail = replay(self.m, 'edit', rules[q[side]], q['steps'])
                self.assertEqual(q[field], trail)
                self.assertEqual(trail[-1]['allow'], yes)
        # Not every increase in a property is beneficial in every explanation.
        lost = next(x for x in r['potential_losses'] if x['added'] == ['code'])
        self.assertEqual(lost['prefix'], ['host'])
        self.assertEqual((len(lost['lose']), len(lost['retain'])), (2, 2))
        self.assertIn('此人是发起人', page(self.m, r))
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_assumption_not_a_decision(self):
        m = self.m
        m['source'] += '来宾拿到码应该能改吧。'
        m['examples'].append(dict(id='extra', quote='来宾拿到码应该能改吧。', trace=['issue', 'edit'],
                                  status='assumed', allow=True))
        r = solve(m, Budget())
        self.assertEqual((len(r['worlds']), r['also_fit_assumed']), (4, 2))
        m['examples'][-1]['status'] = 'given'
        m['examples'][-1]['quote'] = '来宾拿到码'
        with self.assertRaises(ValueError):
            solve(m, Budget())

    def test_context_not_reachable(self):
        # A new exercise: a prerequisite absent from the opening must be conditional.
        self.m['actions']['issue']['requires'] = ['duty']
        r = solve(self.m, Budget())
        self.assertEqual(len(r['worlds']), 1)
        self.assertNotIn(['code'], r['contexts'])
        self.assertFalse(r['questions'])

    def test_same_words_different_result(self):
        row = copy.deepcopy(self.m['examples'][0])
        row.update(id='conflicting', allow=False)
        self.m['examples'].append(row)
        r = solve(self.m, Budget())
        self.assertEqual(r['status'], 'revise')
        self.assertEqual(r['issues'][0]['samples'], ['owner', 'conflicting'])

    def test_reachability_collapse(self):
        # If the goal action is disallowed at the start, it cannot create 'done'.
        m = dict(source='可以试办。初次拒绝。', facts={'done': '完成过'}, initial=[],
                 actions={'try': dict(text='试办', anchor='试办', set=['done'], clear=[])},
                 examples=[dict(id='a', quote='初次拒绝', trace=['try'], status='given', allow=False)])
        r = solve(m, Budget())
        self.assertEqual(r['mask_count'], 2)
        self.assertEqual([w['decisions'] for w in r['worlds']], [[False, None]])
        self.assertEqual(r['questions'], [])

    def test_fixed_conflict(self):
        self.m['actions']['issue']['requires'] = ['host']
        self.assertEqual(solve(self.m, Budget())['status'], 'revise')

    def test_caps(self):
        with self.assertRaises(Limit):
            solve(self.m, Budget(work=4))

    def test_loss_by_self_or_required(self):
        m = dict(source='第一次可以运行。', facts={'x': '完成过'}, initial=[],
                 actions={'go': dict(text='运行', anchor='运行', set=['x'], clear=[])},
                 examples=[dict(id='a', quote='第一次可以运行', trace=['go'], status='given', allow=True)])
        changes = solve(m, Budget())['potential_losses']
        self.assertEqual([(c['action'], c['fails_required'], len(c['lose']), len(c['retain']))
                          for c in changes], [('go', False, 1, 1)])
        m['actions']['add'] = dict(m['actions']['go'], fixed=True)
        m['actions']['go'].update(set=[], requires=['!x'])
        loss, = solve(m, Budget())['potential_losses']
        self.assertEqual((loss['action'], loss['post'], loss['fails_required']), ('add', ['x'], True))
        self.assertIsNone(loss['after'])

    def test_source_and_matching_budget(self):
        from learn_rules import check_quote
        for text in ('可以办吗？', '可以办?', '可以办吧。'):
            with self.assertRaises(ValueError):
                check_quote(text, '可以办', Budget())
        with self.assertRaises(Limit):
            check_quote('可以办。可以办。可以办。', '可以办', Budget(work=2))
        b = Budget()
        before = solve(self.m, b, implications=False)
        self.m['examples'].append(dict(self.m['examples'][-1], id='soft', status='assumed'))
        after = Budget()
        solve(self.m, after, implications=False)
        self.assertGreaterEqual(after.used - b.used, 1 + len(before['worlds']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
