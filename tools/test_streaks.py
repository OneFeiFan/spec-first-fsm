"""Cross-check shortest streak questions with an independent whole-history calculation."""
from itertools import combinations, product
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT/'scripts'))
from premises import Budget, Limit
from spec_only import digest
from streaks import page, solve

SAMPLE = ROOT/'assets/induction/return.json'
FIRST = ['hit'] * 3 + ['reopen', 'hit']
GAP = ['hit', 'hit', 'segment', 'hit']


def model(*rows):
    data = json.loads(SAMPLE.read_text(encoding='utf8'))
    if rows:
        data['observations'] = [dict(row, id=str(i)) for i, row in enumerate(rows)]
    return data


def obs(trace, value=None, **changes):
    row = dict(basis='assumed', anchor='答对', trace=trace, shown=value is not None)
    if value is not None:
        row['available'] = value
    return {**row, **changes}


def history(trace, n, rule):
    """Count successes since the last break by rescanning the prefix. No state pairs or saturation."""
    breaks = {'miss', *(e for e in rule if rule[e] == 'clear')}
    visible = []
    for i, e in enumerate(trace):
        if (e == 'reopen') != bool(visible and not visible[-1]):
            return None
        suffix = trace[1 + max((j for j in range(i+1) if trace[j] in breaks), default=-1):i+1]
        visible.append(e != 'hit' or suffix.count('hit') < n)
    return visible


class Streaks(unittest.TestCase):
    def test_small_independent_search(self):
        for n in (2, 3, 4):
            m = model()
            m['threshold'].update(basis='assumed', count=n)
            r = solve(m, Budget())
            rules = r['rules']
            self.assertEqual({(x['segment'], x['reopen']) for x in rules},
                             set(product(('clear', 'keep'), repeat=2)))
            self.assertEqual(len(rules), 4)
            lengths = {}
            for size in range(1, n+3):
                for t in product(('hit', 'miss', 'reopen', 'segment'), repeat=size):
                    sequences = [history(t, n, rule) for rule in rules]
                    for i, j in combinations(range(4), 2):
                        a, c = sequences[i], sequences[j]
                        if a and c and a[:-1] == c[:-1] and a[-1] != c[-1]:
                            changed = [k for k in rules[i] if rules[i][k] != rules[j][k]]
                            if len(changed) == 1:
                                lengths.setdefault(changed[0], size)
            self.assertEqual(lengths, dict(segment=n+1, reopen=n+2))
            self.assertEqual(r['scenes'].keys(), lengths.keys())
            for key, scene in r['scenes'].items():
                i, j = scene['pair']
                self.assertEqual([k for k in rules[i] if rules[i][k] != rules[j][k]], [key])
                self.assertEqual(len(scene['trace']), lengths[key])
                for idx, run in zip((i, j), scene['runs']):
                    self.assertEqual([x['event'] for x in run], scene['trace'])
                    self.assertEqual([x['available'] for x in run], history(scene['trace'], n, rules[idx]))
                left, right = [[x['available'] for x in run] for run in scene['runs']]
                self.assertEqual(left[:-1], right[:-1])
                self.assertNotEqual(left[-1], right[-1])

    def test_hidden_counter_is_not_a_difference(self):
        m = model()
        m['threshold'].update(count=1, basis='assumed')
        r = solve(m, Budget())
        self.assertEqual(len(r['surviving']), 4)
        self.assertEqual(r['status'], 'same')
        self.assertFalse(r['scenes'])
        self.assertNotIn('？', page(m, r))

    def test_no_synthetic_interruption(self):
        m = model()
        del m['segment']
        r = solve(m, Budget())
        self.assertEqual(len(r['surviving']), 2)
        self.assertEqual(list(r['scenes']), ['reopen'])
        m['observations'] = [dict(obs(GAP, False), id='gap')]
        with self.assertRaises(ValueError):
            solve(m, Budget())

    def test_miss_breaks_and_both_rounds_use_the_same_rule(self):
        for trace in (['hit', 'hit', 'miss', 'hit'], FIRST[:-1] + ['miss', 'hit']):
            self.assertEqual(solve(model(obs(trace, True)), Budget())['surviving'], [0, 1, 2, 3])
        # Carrying over can be inferred from the second reopening, even with a hidden final outcome.
        r = solve(model(obs(FIRST + ['reopen'])), Budget())
        self.assertEqual([r['rules'][i]['reopen'] for i in r['surviving']], ['keep', 'keep'])

    def test_visibility_and_independent_constraints(self):
        for a, c in product((True, False, None), repeat=2):
            m = model(obs(FIRST, a), obs(GAP, c))
            r = solve(m, Budget())
            self.assertEqual(len(r['given_only']), 4)
            self.assertEqual(r['surviving'], [i for i, x in enumerate(r['rules'])
                             if (a is None or a == (x['reopen'] == 'clear'))
                             and (c is None or c == (x['segment'] == 'clear'))])
            questions = [k for k, v in [('reopen', a), ('segment', c)] if v is None]
            self.assertEqual(list(r['scenes']), questions)
            self.assertEqual(r.get('focus'), questions[0] if questions else None)
            self.assertEqual(page(m, r).count('？'), int(bool(questions)))
        r = solve(model(obs(FIRST + ['hit'])), Budget())
        self.assertEqual(r['focus'], 'segment')
        self.assertEqual(r['checks'][0]['rejected'][0]['blocked_step'], 6)

    def test_conflict_and_provenance(self):
        q = '拿出来后答对一回还可以继续'
        m = model(obs(FIRST, True, basis='given', anchor=q), obs(FIRST, False))
        m['source'] += q + '。'
        r = solve(m, Budget())
        self.assertEqual(r['status'], 'conflict')
        self.assertTrue(r['needs_assumption'])
        self.assertNotIn('？', page(m, r))
        m['source'] = m['source'][:-1] + '吗？'
        with self.assertRaisesRegex(ValueError, '未定'):
            solve(m, Budget())
        q = '没拿出来就又答对一回'
        m = model(obs(['hit']*4, basis='given', anchor=q))
        m['source'] += q + '。'
        r = solve(m, Budget())
        self.assertFalse(r['needs_assumption'])
        self.assertTrue(all(x['blocked_step'] == 4 for x in r['checks'][0]['rejected']))

    def test_invalid_inputs_and_budget(self):
        m = model()
        for change in [{'threshold': dict(m['threshold'], count=n)} for n in (0, True, 2.5, 129)] + [
                {'scope': dict(m['scope'], unit='group')}, {'rules': []},
                {'segment': dict(m['segment'], name='换人？')},
                {'segment': dict(m['segment'], anchor='无依据')},
                {'segment': dict(m['segment'], basis='given')},
                {'target': dict(m['target'], basis='decided')},
                {'observations': [dict(obs(FIRST, True), shown=False, id='x')]},
                {'observations': [dict(obs(FIRST), shown=True, id='x')]},
                {'observations': [dict(obs(['edit']), id='x')]}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                solve({**m, **change}, Budget())
        with self.assertRaises(Limit):
            solve(m, Budget(30))

    def test_cli_sample_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, args, code in [('normal', [], 0), ('limited', ['--work', '1'], 3)]:
                out = Path(tmp)/name
                proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(ROOT/'scripts/streaks.py'),
                                       str(SAMPLE), '--out', str(out), *args], capture_output=True)
                self.assertEqual(proc.returncode, code, proc.stderr)
                r = json.loads((out/'streaks.json').read_text(encoding='utf8'))
                human = (out/'scene.md').read_text(encoding='utf8')
                seal = r.pop('seal')
                self.assertEqual(seal, digest(r))
                self.assertEqual(r['input'], digest(model()))
                self.assertFalse(r['adopted'] or r['frozen'])
                if code == 3:
                    self.assertEqual(r['status'], 'unknown')
                    self.assertNotIn('focus', r)
                    self.assertNotIn('？', human)
                    continue
                self.assertEqual(r['assumptions'], ['scope', 'segment'])
                self.assertEqual(r['focus'], 'reopen')
                self.assertEqual(r['scenes']['reopen']['trace'], FIRST)
                self.assertEqual(r['scenes']['segment']['trace'], GAP)
                self.assertEqual(r['excluded']['run'][-1]['event'], 'reopen')
                self.assertFalse(r['excluded']['run'][-1]['available'])
                self.assertNotIn(r['excluded']['rule'], r['rules'])
                self.assertEqual(human.count('？'), 1)
                self.assertIn('第一次就答对', human)
                self.assertNotIn('全班', human)


if __name__ == '__main__':
    unittest.main(verbosity=2)
