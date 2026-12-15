"""Check top-K evidence against independent subset enumeration and hand sums."""
from itertools import combinations, product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from premises import Budget
from spec_only import digest
from top_scores import group, page, score, solve

EXAMPLE = ROOT / 'assets/induction/mileage.json'


def oracle(parts, k, factor, order, tie):
    # A best size-K subset maximizes the sum of its ranking keys.
    # Among tied optima choose the earliest or latest index tuple.
    def total(ids, f):
        return sum(parts[i-1][0] + f * parts[i-1][1] for i in ids)

    options = list(combinations(range(1, len(parts) + 1), min(k, len(parts))))
    key = factor if order == 'weighted' else 1
    best = max(total(ids, key) for ids in options)
    pick = min if tie == 'earlier' else max
    chosen = pick(ids for ids in options if total(ids, key) == best)
    return dict(eligible=True, selected=list(chosen), score=total(chosen, factor))


class TopScores(unittest.TestCase):
    def test_tiny_subsets(self):
        for parts in product([(1, 0), (0, 1), (2, 0), (1, 1)], repeat=3):
            rows = [group(a, b, 2) for a, b in parts]
            for k, order, tie in product((1, 2, 3), ('raw', 'weighted'), ('earlier', 'later')):
                self.assertEqual(score(rows, k, order, tie), oracle(parts, k, 2, order, tie))

    def test_old_scope_and_shortfall(self):
        m = read(EXAMPLE)
        del m['change']
        r = solve(m, Budget())
        self.assertFalse({'order', 'tie'} & r.keys())
        self.assertEqual(r['exact']['before'], r['exact']['after'])
        self.assertEqual(r['short']['cap'], dict(eligible=True, selected=[1], score=1))
        self.assertEqual(r['short']['minimum'], dict(eligible=False, selected=[], score=None))

    def test_another_unit_and_factor(self):
        m = dict(source='每月按每家总用量，取用量最多的两批来加。',
                 top=dict(period='每月', owner='每家', measure='用量', group='批', k=2,
                          anchor='取用量最多的两批来加'),
                 change=dict(source='次月起，夜间用量计三倍。', effective='次月起', apply_to='segment',
                             segment='夜间用量', factor=3, anchor='夜间用量计三倍'))
        r = solve(m, Budget())
        self.assertEqual([g['raw'] for g in r['order']['groups']], [3, 2, 1])
        self.assertEqual([r['order'][p]['score'] for p in ('raw', 'weighted')], [5, 6])
        self.assertEqual(r['exact']['after']['score'], 5)
        self.assertNotIn('里程', page(m, r))
        m['source'] = m['source'].replace('两批', '一批')
        m['top'].update(k=1, anchor='取用量最多的一批来加')
        r = solve(m, Budget())
        self.assertNotIn('short', r)
        self.assertEqual(len(r['tie']['groups']), 2)

    def test_only_unsettled_differences(self):
        m = read(EXAMPLE)
        m['source'] += '必须满三天。'
        m['fixed'] = dict(short=dict(value='minimum', anchor='必须满三天'),
                          order=dict(value='raw', anchor='跑得最远'))
        r = solve(m, Budget())
        self.assertFalse({'short', 'order'} & r.keys())
        self.assertIn('tie', r)
        m['change']['source'] += '并列取较早的。'
        m['fixed']['tie'] = dict(value='earlier', anchor='并列取较早的')
        self.assertNotIn('tie', solve(m, Budget()))
        del m['fixed']['tie']
        m['change']['source'] = '下周起，跟团一起跑的那段里程算双倍。按折算后的里程挑。'
        m['fixed']['order'] = dict(value='weighted', anchor='按折算后的里程挑')
        self.assertFalse({'tie', 'order'} & solve(m, Budget()).keys())

    def test_reject_wider_multiplier_and_invented_evidence(self):
        for key, value in [('apply_to', 'group'), ('effective', '这周起'), ('segment', '全部里程'),
                           ('factor', True), ('factor', 1), ('anchor', '算双倍'),
                           ('source', '下周起，跟团一起跑的那段里程算双倍吗？')]:
            m = read(EXAMPLE)
            m['change'][key] = value
            with self.assertRaises(ValueError):
                solve(m, Budget())
        m = read(EXAMPLE)
        for k in [0, True, 3.0, 33]:
            with self.assertRaises(ValueError):
                solve(dict(m, top=dict(m['top'], k=k)), Budget())
        for extra in [dict(answers=[11, 12]), dict(fixed={'order': dict(value='raw', anchor='未说过')})]:
            with self.assertRaises(ValueError):
                solve(dict(m, **extra), Budget())

    def test_cli_scores_and_bound(self):
        with TemporaryDirectory() as tmp:
            for code, args in [(0, []), (3, ['--work', '1'])]:
                out = Path(tmp) / str(code)
                cmd = [sys.executable, '-I', '-B', '-X', 'utf8', ROOT / 'scripts/top_scores.py',
                       EXAMPLE, '--out', out, *args]
                p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf8')
                self.assertEqual(p.returncode, code, p.stderr)
                r = read(out / 'scores.json')
                self.assertEqual(r.pop('seal'), digest(r))
                self.assertEqual(r['input'], digest(read(out / 'input.json')))
                self.assertFalse(r['adopted'] or r['frozen'])
                if code:
                    self.assertEqual(r['status'], 'unknown')
                    self.assertFalse({'short', 'order', 'tie', 'exact'} & r.keys())
                    continue
                self.assertEqual(r['basis'], 'assumed')
                self.assertEqual([r['exact'][x]['score'] for x in ('before', 'after')], [4, 5])
                self.assertEqual(r['exact']['groups'][-1], dict(plain=1, marked=1, raw=2, weighted=3))
                order = r['order']
                self.assertEqual([g['raw'] for g in order['groups']], [4, 4, 3, 2])
                self.assertEqual(order['proposal'], 'weighted')
                self.assertEqual(order['raw'], dict(eligible=True, selected=[1, 2, 3], score=11))
                self.assertEqual(order['weighted'], dict(eligible=True, selected=[1, 2, 4], score=12))
                tie = r['tie']
                self.assertEqual([g['raw'] for g in tie['groups']], [2, 2, 1, 1])
                self.assertEqual([tie['before'][x]['score'] for x in ('earlier', 'later')], [5, 5])
                self.assertEqual([tie[x]['score'] for x in ('earlier', 'later')], [5, 6])
                self.assertIn('另行确认', (out / 'scene.md').read_text(encoding='utf8'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
