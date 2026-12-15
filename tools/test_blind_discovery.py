"""Synthetic inputs only. Never opens trial material."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd


def sample(prefix='A', size=1):
    source = [dict(id=i, text=f'合成原话 {prefix}{i}') for i in range(size)]
    items = [dict(scene='情境', decision=f'决定 {i}', left='甲', right='乙') for i in range(4)]
    answers = [dict(id=i, items=items, prompt='不公开提问', why='不公开理由', notes='不公开备注')
               for i in reversed(range(size))]
    return source, answers, deepcopy(answers)


def sheets(directory):
    opened, preset = [], []
    for row in bd.read(directory / 'key.json')['cases']:
        a, b = row['base'], row['research']
        groups = ['共有', '共有', '另一决定', '无效', '共有', '共有', '另一决定', '另一决定']
        marks = {k: dict(group=g, score=v) for k, g, v in zip(a + b, groups, [2, 3, 1, 0, 2, 2, 1, 3])}
        opened.append(dict(id=row['id'], items=marks))
        preset.append(dict(id=row['id'], points=[{a[0]: 1, b[1]: .5, b[3]: 1}, {a[1]: .5, b[0]: .5}, {}]))
    return opened, preset


class Discovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def files(self, prefix, *data):
        paths = [self.root / f'{prefix}{i}.json' for i in range(len(data))]
        for path, value in zip(paths, data):
            bd.write(path, value)
        return paths

    def prepare(self, prefix='A', size=1):
        directory = self.root / prefix
        bd.prepare(*self.files(prefix, *sample(prefix, size)), directory)
        return directory

    def test_blind_and_comparison(self):
        directory = self.prepare()
        paper, = bd.read(directory / 'blind.json')
        self.assertEqual(set(paper), {'id', 'text', 'items'})
        self.assertEqual(len({i['key'] for i in paper['items']}), 8)
        for item in paper['items']:
            self.assertEqual(set(item), {'key', *bd.FIELDS})
        opened, preset = sheets(directory)
        bd.seal(directory, *self.files('open', opened, opened))
        result, _ = bd.group(directory, self.files('pre', preset, preset))
        case, = result['judges'][0]['cases']
        all_items, top3 = case['all'], case['top3']
        self.assertEqual(all_items['shared_groups'], ['共有'])
        self.assertEqual(all_items['base']['useful'], 1)
        self.assertEqual(all_items['base']['zero'], 1)
        self.assertEqual(all_items['research']['only_groups'], ['另一决定'])
        self.assertEqual(all_items['research']['points'], [1, .5, 0])
        self.assertEqual(all_items['delta'], 1)
        self.assertEqual(top3['delta'], 0)
        self.assertEqual(top3['research']['points'], [.5, .5, 0])
        self.assertEqual(top3['base']['zero'], 0)
        with self.assertRaisesRegex(ValueError, '两组六案'):
            bd.summary(directory, directory)

    def test_bad_answers(self):
        for i, change in enumerate((lambda a: a.pop(), lambda a: a[0].pop('notes'),
                                    lambda a: a[0]['items'][1].update(left=' '),
                                    lambda a: a[0]['items'][0].update(source='泄漏'),
                                    lambda a: a[0]['items'].extend(a[0]['items']))):
            source, first, other = sample()
            change(first)
            with self.assertRaises(ValueError):
                bd.prepare(*self.files(str(i), source, first, other), self.root / 'bad')
        duplicate = self.root / 'duplicate.json'
        duplicate.write_text('{"key":1,"key":2}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '重复字段'):
            bd.read(duplicate)

    def test_incomplete_or_illegal_scores(self):
        directory = self.prepare()
        blind = bd.read(directory / 'blind.json')
        opened, preset = sheets(directory)
        key = next(iter(opened[0]['items']))
        for value in ('2', True, -1, 4, .5, None):
            bad = deepcopy(opened)
            bad[0]['items'][key]['score'] = value
            with self.assertRaises(ValueError):
                bd.validate(blind, [opened, bad], False)
        for point in ({key: True}, {key: '1'}, {key: 0}, {key: .25}, {'unknown': 1}, None):
            bad = deepcopy(preset)
            bad[0]['points'][1] = point
            with self.assertRaises(ValueError):
                bd.validate(blind, [bad, preset], True)
        preset[0]['points'].pop()
        with self.assertRaisesRegex(ValueError, '三个预设'):
            bd.validate(blind, [preset, preset], True)
        opened[0]['items'].pop(key)
        with self.assertRaisesRegex(ValueError, '编号缺漏'):
            bd.validate(blind, [opened, opened], False)

    def test_seal_before_presets_and_protect_existing_scores(self):
        directory = self.prepare()
        opened, preset = sheets(directory)
        op = self.files('open', opened, opened)
        pre = self.files('pre', preset, preset)
        with self.assertRaisesRegex(FileNotFoundError, 'open.json'):
            bd.group(directory, pre)
        with self.assertRaisesRegex(ValueError, '同一文件'):
            bd.seal(directory, op[0], op[0])
        bd.seal(directory, *op)
        with self.assertRaises(FileExistsError):
            bd.seal(directory, *op)
        path = directory / 'open.json'
        path.write_text(path.read_text(encoding='utf-8').replace('共有', '改分'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '封存'):
            bd.group(directory, pre)
        self.assertFalse((directory / 'preset.json').exists())

    def test_two_groups_two_independent_judges(self):
        dirs = [self.prepare(prefix, 6) for prefix in ('A', 'B')]
        for directory in dirs:
            opened, preset = sheets(directory)
            second = deepcopy(opened)
            for row in second:
                for mark in row['items'].values():
                    if mark['group'] == '另一决定':
                        mark['score'] = 1
            bd.seal(directory, *self.files(directory.name + 'open', opened, second))
            bd.group(directory, self.files(directory.name + 'pre', preset, preset))
        result = bd.summary(*dirs)
        first, second = result['judges']
        self.assertEqual(first['total']['all']['wins'], 12)
        self.assertEqual(first['total']['all']['research']['high_full'], 12)
        self.assertEqual(first['groups'][0]['all']['research']['preset'], 9)
        self.assertEqual(second['total']['all']['ties'], 12)
        self.assertTrue(first['quantitative_pass'])
        self.assertFalse(second['quantitative_pass'])
        self.assertFalse(result['quantitative_pass'])
        with self.assertRaisesRegex(ValueError, '重复'):
            bd.summary(dirs[0], dirs[0])

    def test_limits_are_inclusive_and_independent(self):
        groups = [{'all': {'delta': 3}}, {'all': {'delta': 3}}]
        total = dict(delta=6, wins=6, losses=5, base=dict(preset=30, high_full=10, zero=4),
                     research=dict(preset=29, high_full=9, zero=5, n=50))
        self.assertTrue(all(bd.checks(groups, total).values()))
        for field, change in [('net_six', dict(delta=5)), ('more_wins', dict(wins=5)),
                              ('zero_count', dict(base=dict(total['base'], zero=3))),
                              ('zero_rate', dict(research=dict(total['research'], n=49))),
                              ('preset', dict(research=dict(total['research'], preset=28.5))),
                              ('high_full', dict(research=dict(total['research'], high_full=8)))]:
            checks = bd.checks(groups, dict(total, **change))
            self.assertEqual([k for k, passed in checks.items() if not passed], [field])
        groups[0]['all']['delta'] = 0
        self.assertFalse(bd.checks(groups, total)['both_positive'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
