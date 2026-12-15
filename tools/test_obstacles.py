"""Tiny counterexamples and supervisory control oracles, no project code."""
from itertools import combinations, product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from learn_rules import check_quote
from obstacles import solve, nonblocking, page, regress
from premises import Budget, Limit


def op(name, needs=(), adds=(), loses=(), unless=()):
    return dict(say=name, quote=name, needs=list(needs), unless=list(unless),
                adds=list(adds), loses=list(loses))


def model(actions, initial, external=(), joint=()):
    ids = {k for a in actions.values() for f in ('needs', 'adds', 'loses', 'unless') for k in a[f]}
    return dict(source='promise. ' + '. '.join(actions) + '.', facts={k: k for k in ids},
                initial=list(initial), actions=actions,
                agency={k: 'external' if k in external else 'joint' if k in joint else 'local' for k in actions},
                promise=dict(trigger='start', finish=['finish'], say='done', quote='promise', basis='given'))


def subsets(values):
    for size in range(len(values) + 1):
        yield from map(set, combinations(values, size))


def independent(nodes, edges):
    """Enumerate every supervisor domain and every external closure, with a direct path test."""
    union = set()
    for selected in subsets(nodes):
        if any(edges[s].get('outside') not in selected | {None} for s in selected):
            continue
        for node in selected:
            reached = {node}
            for _ in range(len(selected)):
                reached |= {t for s in list(reached) if s is not None
                            for t in edges[s].values() if t is None or t in selected}
            if None not in reached:
                break
        else:
            union |= selected
    return union


class GoalReview(unittest.TestCase):
    def test_nonblocking_oracle(self):
        left, right = (True, frozenset({'x'})), (True, frozenset({'y'}))
        nodes = (left, right)
        # Each may have a finishing edge and one optional outside edge to either node.
        for a, b, c, d in product((0, 1), (0, 1), (None, left, right), (None, left, right)):
            edges = {left: {}, right: {}}
            if a:
                edges[left]['finish'] = None
            if b:
                edges[right]['finish'] = None
            if c:
                edges[left]['outside'] = c
            if d:
                edges[right]['outside'] = d
            edges[left]['move'] = right
            live, kept, _ = nonblocking(edges, {'finish': 'local', 'outside': 'external', 'move': 'joint'}, Budget())
            self.assertEqual(set(live) - {None}, independent(nodes, edges))
            for s, table in kept.items():
                self.assertEqual(table, {a: t for a, t in edges[s].items() if t in live})

    def test_two_losses_and_trigger(self):
        r = solve(read(ROOT / 'assets/obstacles/exhibit.json'), Budget())
        self.assertEqual((r['pending_states'], r['live'], r['protected']), (4, 3, 2))
        self.assertEqual(r['admission']['status'], 'candidate')
        self.assertEqual(r['admission']['entries'][0]['steps'], ['authorize', 'accept'])
        self.assertEqual(r['would_limit'], ['accept'])
        issue, = r['frontier']
        self.assertEqual(issue['minimum_tests'], [['!signed']])
        self.assertEqual(issue['preparation']['outside'], ['authorize'])
        self.assertFalse(issue['preparation']['under_supervisor'])
        for record in r['routes']:
            routes = [{'show_original'}, {'show_copy'} if 'signed' in record['facts']
                      else {'authorize', 'show_copy'}]
            all_cut = [missing for missing in subsets(set.union(*routes))
                       if all(choice & missing for choice in routes)]
            oracle = {frozenset(m) for m in all_cut if not any(y < m for y in all_cut)}
            self.assertEqual({frozenset(c['together']) for c in record['cuts']['avoid_losing']}, oracle)

    def test_external_start_and_never_admit(self):
        actions = dict(start=op('start', unless='p', adds='p'), drain=op('drain', unless='p', loses='f'),
                       finish=op('finish', needs='pf'))
        m = model(actions, 'f', external=['start'], joint=['finish'])
        r = solve(m, Budget())
        self.assertEqual(r['admission']['status'], 'candidate')
        self.assertEqual(r['would_limit'], ['drain'])
        self.assertTrue(r['entry']['external_bad_entry'])
        m['agency']['drain'] = 'external'
        r = solve(m, Budget())
        self.assertEqual(r['admission']['status'], 'external_path')
        self.assertEqual(r['admission']['path'], ['drain', 'start'])
        self.assertFalse(r['would_limit'])
        m['agency']['start'] = 'local'
        m['initial'] = []
        r = solve(m, Budget())
        self.assertEqual(r['admission']['status'], 'no_admission')
        self.assertFalse(r['entry']['viable'])

    def test_detour_must_be_safe(self):
        m = model(dict(
            start=op('start', unless='p', adds='p'),
            release=op('release', needs='pm', loses='m'),
            finish=op('finish', needs='pm'),
            reserve=op('reserve', needs='ps'),
            temporary=op('temporary', needs='pm', adds='sh'),
            zsafe=op('zsafe', needs='pm', adds='s'),
            destroy=op('destroy', needs='h', loses='ms')), 'm', external=['destroy'])
        m['promise']['finish'].append('reserve')
        r = solve(m, Budget())
        finding = next(x for x in r['frontier'] if x['prefix'] == ['start'] and x['event'] == 'release')
        self.assertTrue(finding['protected_start'])
        self.assertEqual(finding['preparation']['first'], ['zsafe'])
        self.assertIn('temporary', r['would_limit'])
        self.assertIn('zsafe', page(m, r))

    def test_monitor_survives_bookkeeping(self):
        actions = dict(start=op('start', needs='i', adds='p', loses='i'), erase=op('erase', loses='p'),
                       finish=op('finish', needs='p'))
        result = solve(model(actions, 'i', external=['erase']), Budget())
        self.assertEqual(result['frontier'][0]['event'], 'erase')
        self.assertEqual(result['live'], 1)
        self.assertEqual(result['protected'], 0)

    def test_wp_truth_table(self):
        ops = {'one': ({'a'}, {'b'}, {'c'}, {'a'}), 'two': ({'c'}, {'a', 'd'}, {'b'}, set())}
        need, ban = regress(['one', 'two'], ops, Budget())
        for s in subsets('abcd'):
            allowed = 'a' in s and 'b' not in s
            later = s - {'a'} | {'c'}
            allowed = allowed and 'c' in later and not {'a', 'd'} & later
            self.assertEqual(allowed, need <= s and not ban & s)

    def test_overlap_never_and_cap(self):
        actions = dict(start=op('start', adds='p'), finish=op('finish', needs='p'))
        self.assertEqual(solve(model(actions, ''), Budget())['status'], 'revise')
        actions['start']['needs'] = ['p']
        self.assertEqual(solve(model(actions, ''), Budget())['status'], 'untriggered')
        with self.assertRaises(Limit):
            solve(read(ROOT / 'assets/obstacles/exhibit.json'), Budget(), cap=1)

    def test_uncertain_action(self):
        m = model(dict(start=op('start', adds='p', unless='p'), finish=op('finish', needs='p')), '')
        m['source'] = 'start. promise. Can we finish?'
        r = solve(m, Budget())
        self.assertEqual(r['tentative_actions'], ['finish'])
        self.assertIn('未定措辞', page(m, r))
        check_quote('A. May B?', 'A.', Budget())
        with self.assertRaises(ValueError):
            check_quote('A. May B?', 'B', Budget())


if __name__ == '__main__':
    unittest.main(verbosity=2)
