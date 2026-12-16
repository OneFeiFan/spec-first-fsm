"""Synthetic calibration sheets only."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd
import blind_novelty as bn
from test_blind_discovery import sample


class Novelty(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def files(self, prefix, *data):
        paths = [self.root / f'{prefix}{i}.json' for i in range(len(data))]
        for path, value in zip(paths, data):
            bd.write(path, value)
        return paths

    def prepare(self, name, late=False):
        directory = self.root / name
        bd.prepare(*self.files(name, *sample(name, 6)), directory)
        prior, matches, first, second, preset = [], [], [], [], []
        for row in bd.read(directory / 'key.json')['cases']:
            case = row['id']
            a, b = row['base'], row['research']
            prior.append(dict(id=case, known=['原已知', '另一已知', '规则三', '规则四']))
            matches.append(dict(id=case, matches={'原已知': 1, '另一已知': 2} if late else {'原已知': 1}))
            # 甲版的同名低分项不能借乙版的例子升级。共同项同版重复也只算一次。
            base = [('共同', 3), ('共同', 2), ('原已知', 2), ('另一已知', 2) if late else ('新', 1)]
            research = [('共同', 2), ('共同', 2), ('新', 3), ('局部', 1)]
            if late:
                research[2], research[3] = research[3], research[2]
            marks = {k: dict(group=g, score=v) for k, (g, v) in zip(a + b, base + research)}
            first.append(dict(id=case, items=marks))
            second.append(dict(id=case, items={k: dict(group='二' + m['group'], score=m['score'])
                                               for k, m in marks.items()}))
            preset.append(dict(id=case, points=[{a[0]: 1, b[0]: 1}, {}, {}]))
        other = [dict(id=r['id'], matches={}) for r in matches]
        bd.seal(directory, *self.files(name + 'open', first, second))
        return directory, self.files(name + 'match', prior, matches, other), self.files(name + 'pre', preset, preset)

    def run_round(self, late=False):
        dirs = []
        for name in ('C', 'D'):
            directory, matches, preset = self.prepare(name, late)
            before = (directory / 'open.json').read_bytes()
            bn.seal(directory, *matches)
            self.assertEqual(before, (directory / 'open.json').read_bytes())
            bd.group(directory, preset)
            dirs.append(directory)
        return bn.summary(*dirs)

    def test_independent_subtraction(self):
        result = self.run_round()
        first, second = result['judges']
        self.assertEqual(first['open']['total']['all']['delta'], 0)
        self.assertEqual(first['groups'][0]['all']['delta'], 6)
        self.assertEqual(first['cases'][0]['all']['delta'], 1)
        self.assertEqual(first['total']['all']['shared'], 12)
        self.assertEqual(first['total']['all']['base'], dict(new=12, only=0))
        self.assertEqual(first['total']['all']['research'], dict(new=24, only=12))
        self.assertEqual(first['total']['top3']['delta'], 12)
        self.assertTrue(first['quantitative_pass'])
        self.assertEqual(second['total']['all']['ties'], 12)
        self.assertFalse(result['quantitative_pass'])

    def test_gain_only_at_rank_four_and_raw_loss(self):
        first = self.run_round(late=True)['judges'][0]
        self.assertEqual(first['total']['all']['delta'], 12)
        self.assertEqual(first['total']['top3']['delta'], 0)
        self.assertEqual({k for k, ok in first['checks'].items() if not ok}, {'top3_positive', 'open_retained'})

    def test_own_groups_only_and_known_indices(self):
        directory, paths, _ = self.prepare('C')
        _, _, judges, _ = bn.opened(directory)
        prior, matches, other = map(bd.read, paths)
        for value in (True, 0, 5, 1.0, '2', None):
            bad = deepcopy(matches)
            bad[0]['matches']['原已知'] = value
            with self.assertRaisesRegex(ValueError, '整数'):
                bn.validate(prior, [bad, other], judges)
        with self.assertRaisesRegex(ValueError, '本人'):
            bn.validate(prior, [other, matches], judges)
        with self.assertRaisesRegex(ValueError, '案号|六案|6 案'):
            bn.validate(prior, [matches[:-1], other], judges)
        prior[0]['known'].pop()
        with self.assertRaisesRegex(ValueError, '四条'):
            bn.validate(prior, [matches, other], judges)

    def test_seal_order_and_integrity(self):
        directory, matches, preset = self.prepare('C')
        bd.group(directory, preset)
        with self.assertRaisesRegex(ValueError, '事后'):
            bn.seal(directory, *matches)
        directory, matches, preset = self.prepare('D')
        bn.seal(directory, *matches)
        with self.assertRaises(FileExistsError):
            bn.seal(directory, *matches)
        bd.group(directory, preset)
        path = directory / 'novelty.json'
        path.write_text(path.read_text(encoding='utf-8').replace('规则四', '改动'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '封存'):
            bn.group(directory, 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
