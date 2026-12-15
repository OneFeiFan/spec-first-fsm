"""Tiny assignment oracles, independent shortage checks and source boundaries."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from allocation import solve, page, verify
from contrast import read
from premises import Budget, Limit
from spec_only import digest


def batch(choices):
    return dict(source='每个岗位安排一人，同一人不能兼岗。',
                promise=dict(say='每个岗位一人，不能兼岗', basis='given', quote='每个岗位安排一人，同一人不能兼岗'),
                case=dict(choices=choices, basis='assumed', quote='每个岗位安排一人'))


def set_policy(m, value):
    text = {'assigned': '只给定下的人留档', 'all': '全体候选都得专门留档', 'defer': '留档先不定'}[value]
    m['source'] += text + '。'
    m['policy'] = dict(value=value, quote=text)


class Allocation(unittest.TestCase):
    def test_tiny_truth_table(self):
        # Independent enumeration allows each item to remain empty as well.
        lists = [[], ['x'], ['y'], ['x', 'y']]
        for left, right in product(lists, repeat=2):
            options = {'a': left, 'b': right}
            best = max(len({a, b} - {None}) for a in left + [None] for b in right + [None])
            all_ok = bool(left and right and set(left).isdisjoint(right))
            r = solve(batch(options), Budget())
            self.assertEqual(r['feasible'], dict(assigned=(best == 2), all=all_ok))
            self.assertEqual(len(r['matching']['assignment']), best)
            self.assertEqual(r['kind'] == 'ask', best == 2 and not all_ok)
            self.assertEqual(page(r).count('？'), int(r['kind'] == 'ask'))
            self.assertEqual(r['status'] == 'blocked', best < 2)
            if r['conflict']:
                self.assertIn(r['conflict']['person'], set(left) & set(right))

    def test_reassign_existing_item(self):
        graph = {'a': ['x', 'y'], 'b': ['x']}
        r = solve(batch(graph), Budget())
        self.assertEqual(r['matching']['assignment'], {'a': 'y', 'b': 'x'})
        self.assertEqual(r['matching'], solve(batch({'b': ['x'], 'a': ['y', 'x']}), Budget())['matching'])

    def test_pairs_succeed_together_fail(self):
        # Extra people outside the three-item bottleneck cannot fill those jobs.
        m = batch({'a': ['x', 'y'], 'b': ['x', 'y'], 'c': ['x', 'y'], 'd': ['u', 'v']})
        r = solve(m, Budget())
        self.assertEqual((r['status'], r['kind']), ('blocked', 'same'))
        self.assertEqual(r['matching']['hall'], dict(items=['a', 'b', 'c'], people=['x', 'y'], missing=1))
        self.assertNotIn('？', page(r))
        for key, value in [('items', ['a', 'b']), ('people', ['x']), ('missing', True)]:
            bad = deepcopy(r['matching'])
            bad['hall'][key] = value
            with self.assertRaises(ValueError):
                verify(m['case']['choices'], bad)

    def test_two_shortages_and_bad_assignment(self):
        graph = {'a': [], 'b': ['x'], 'c': ['x'], 'd': ['y']}
        match = solve(batch(graph), Budget())['matching']
        self.assertEqual(match['hall'], dict(items=['a', 'b', 'c'], people=['x'], missing=2))
        with self.assertRaises(ValueError):
            verify(graph, dict(match, hall=None))
        with self.assertRaises(ValueError):
            verify(graph, dict(match, assignment={'b': 'x', 'c': 'x'}))

    def test_settled_or_held(self):
        for value in ('assigned', 'all', 'defer'):
            m = batch({'a': ['x'], 'b': ['x', 'y']})
            set_policy(m, value)
            r = solve(m, Budget())
            self.assertNotIn('？', page(r))
            if value == 'defer':
                self.assertNotIn('feasible', r)
                self.assertEqual(r['kind'], 'deferred')
            else:
                self.assertEqual(r['feasible'], {value: value == 'assigned'})
                self.assertEqual(r['kind'], 'given')
            m.pop('case')
            m['probe'] = dict(items=['a', 'b'], quote='岗位')
            self.assertNotIn('case', solve(m, Budget()))

    def test_defer_needs_an_explicit_pause(self):
        for phrase in ('留档我还没想好。', '不要暂缓。', '暂缓吗？', '暂缓。'):
            m = batch({'甲岗': ['阿明']})
            m['source'] += phrase
            m['policy'] = dict(value='defer', quote='暂缓' if '暂缓' in phrase else '留档')
            if phrase == '暂缓。':
                self.assertEqual(solve(m, Budget())['kind'], 'deferred')
            else:
                with self.assertRaisesRegex(ValueError, '明确暂缓'):
                    solve(m, Budget())

    def test_bad_scope_and_budget(self):
        m = batch({'a': ['x']})
        for bad in (None, {}, {'a': None}, {'a': ['x', 'x']}, {'a': [' x']}, {'a': [False]},
                    {str(i): [] for i in range(129)}):
            with self.assertRaises(ValueError):
                solve(batch(bad), Budget())
        with self.assertRaises(Limit):
            solve(m, Budget(work=1))
        for p in (dict(value='assigned', quote='无此依据'), dict(value='all', quote='全体留档')):
            m['source'] += '应该全体留档吗？'
            with self.assertRaises(ValueError):
                solve(dict(m, policy=p), Budget())
        m['promise']['quote'] = '全体留档'
        with self.assertRaises(ValueError):
            solve(m, Budget())

    def test_generated_cli_and_limit(self):
        with TemporaryDirectory() as tmp:
            for code, extra in [(0, []), (3, ['--work', '1'])]:
                dest = Path(tmp) / str(code)
                cmd = [sys.executable, '-I', '-B', '-X', 'utf8', ROOT / 'scripts/allocation.py',
                       ROOT / 'assets/induction/cast.json', '--out', dest, *extra]
                proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf8')
                self.assertEqual(proc.returncode, code, proc.stderr)
                r = read(dest / 'allocation.json')
                self.assertEqual(r.pop('seal'), digest(r))
                self.assertEqual(r['input'], digest(read(dest / 'input.json')))
                self.assertFalse(r['frozen'] or r['adopted'])
                if code:
                    self.assertEqual(r['status'], 'unknown')
                    self.assertNotIn('matching', r)
                    continue
                self.assertEqual(r['case']['basis'], 'assumed')
                self.assertEqual(r['promise']['basis'], 'proposed')
                self.assertEqual(r['matching']['assignment'], {'第一出戏的主角': '甲', '第二出戏的主角': '乙'})
                self.assertEqual(sum(map(len, r['case']['choices'].values())), 3)
                self.assertEqual(r['conflict']['person'], '甲')
                scene = (dest / 'scene.md').read_text(encoding='utf8')
                self.assertIn('假如', scene)
                self.assertEqual(scene.count('？'), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
