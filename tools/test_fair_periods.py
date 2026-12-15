"""Compare period witnesses with tiny sets of independently enumerated schedules."""
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from fair_periods import page, solve
from premises import Budget
from spec_only import digest

EXAMPLE = ROOT / 'assets/induction/fair-periods.json'


def oracle(probe):
    """Enumerate whole words. Reject any choice outranked by a peer at that point."""
    people = list(probe['initial'])
    sizes = probe['sizes']
    rank = {x: probe['order'].index(x) if 'order' in probe else 0 for x in people}

    def schedules(base, length):
        for word in product(people, repeat=length):
            def score(x, i):
                return base[x] + word[:i].count(x), rank[x]

            if all(score(x, i) <= score(y, i) for i, x in enumerate(word) for y in people):
                yield word

    out = {}
    for size in sizes:
        for past in schedules(probe['initial'], size):
            carried = {x: probe['initial'][x] + past.count(x) for x in people}
            plans = [list(schedules(base, max(sizes))) for base in (dict.fromkeys(people, 0), carried)]
            for i in range(max(sizes)):
                for prefix in {word[:i] for word in plans[0]}:
                    opts = [{word[i] for word in group if word[:i] == prefix} for group in plans]
                    if opts[1] and opts[0] != opts[1]:
                        out[past, prefix] = opts
    return out


class FairPeriods(unittest.TestCase):
    def test_tiny_schedules(self):
        for n in (1, 2, 3):
            names = 'ABC'[:n]
            for start, sizes, ordered in product(product((0, 1), repeat=n), ([1], [2], [3, 1]), (False, True)):
                m = read(EXAMPLE)
                p = m['probe']
                p.update(sizes=sizes, initial=dict(zip(names, start)))
                if ordered:
                    p['order'] = list(reversed(names))
                else:
                    del p['order']
                expected = oracle(p)
                r = solve(m, Budget())
                self.assertEqual(r['status'], 'conditional' if expected else 'same', p)
                self.assertEqual(page(m, r).count('？'), int(bool(expected)), p)
                if not expected:
                    continue
                w = r['witness']
                step = w['following']
                past, prefix = tuple(w['previous']), tuple(step['common'])
                self.assertEqual(w['length'], min(len(a) + len(b) + 1 for a, b in expected), p)
                self.assertEqual(w['length'], len(past) + len(prefix) + 1)
                self.assertEqual(expected[past, prefix], [set(step[k]['options']) for k in ('reset', 'carry')])
                self.assertEqual(step['period_size'], min(k for k in sizes if k >= len(prefix) + 1))

    def test_shared_first_slot(self):
        m = read(EXAMPLE)
        m['probe'].update(initial={'甲': -1, '乙': 2}, sizes=[2], order=['甲', '乙'])
        step = solve(m, Budget())['witness']['following']
        self.assertEqual(step['common'], ['甲'])
        self.assertEqual(step['carry']['least'], ['甲', '乙'])
        self.assertEqual(step['carry']['options'], ['甲'])
        self.assertEqual(step['reset']['options'], ['乙'])

    def test_invalid(self):
        for fields in [dict(eligible='some'), dict(sizes=[True]), dict(sizes=[1, 1]),
                       dict(initial={'甲': False}), dict(order=['甲', '乙', '乙']), dict(order=None)]:
            m = read(EXAMPLE)
            m['probe'].update(fields)
            with self.assertRaises(ValueError):
                solve(m, Budget())
        m = read(EXAMPLE)
        m['anchor'] = '按月轮匀'
        with self.assertRaises(ValueError):
            solve(m, Budget())

    def test_example_and_budget(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
            for code, extra in [(0, []), (3, ['--work', '8'])]:
                out = Path(temp) / str(code)
                cmd = [sys.executable, '-B', ROOT/'scripts/fair_periods.py', EXAMPLE, '--out', out, *extra]
                cp = subprocess.run(cmd, capture_output=True)
                self.assertEqual(cp.returncode, code, cp.stderr)
                r = read(out/'fair-periods.json')
                self.assertEqual(r.pop('seal'), digest(r))
                self.assertEqual(r['input'], digest(read(out/'input.json')))
                self.assertFalse(r['adopted'] or r['frozen'])
                text = (out/'scene.md').read_text(encoding='utf8')
                if code:
                    self.assertEqual(r['status'], 'unknown')
                    self.assertNotIn('witness', r)
                    self.assertNotIn('？', text)
                    continue
                w = r['witness']
                self.assertEqual(w['length'], 9)
                self.assertEqual(w['assigned'], {'甲': 3, '乙': 3, '丙': 2})
                self.assertEqual(w['following']['reset']['options'], ['甲'])
                self.assertEqual(w['following']['carry']['options'], ['丙'])
                self.assertEqual(text.count('？'), 1)


if __name__ == '__main__':
    unittest.main()
