"""Check attribution, known-rule exclusions and incomplete ballots on invented data."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blind_discovery import read, write, prepare
from blind_owner import pool, pack, prerecord, results


class Owner(unittest.TestCase):
    def test_registered_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target, source, notes = root/'case', root/'source', root/'before'
            notes.write_text('事前没有想过', encoding='utf8')
            write(source, [dict(id='S', text='想查作品')])
            record = (root/'record', root/'base', root/'research')
            for folder in record[1:]:
                folder.mkdir()
                (folder/'SKILL.md').write_text(folder.name, encoding='utf8')
            write(record[0], prerecord(read(source), notes, *record[1:]))
            for name in ('A', 'B'):
                write(root/name, [dict(id='S', prompt='首问', why='可能遗漏', notes='待确认',
                    items=[dict(scene='一次', decision=name, left='左', right='右')])])
            prepare(source, root/'A', root/'B', target)
            other = root/'other'
            other.write_text('补写', encoding='utf8')
            for before, versions in [(other, record), (notes, (record[0], record[2], record[1]))]:
                with self.assertRaisesRegex(ValueError, '试答前'):
                    pool(target, before, versions)
            pool(target, notes, record)
            items = read(target/'owner-pool.json')['items']
            write(root/'merge', [dict(keys=[i['key']], question=i['decision'], prior='') for i in items])
            pack(target, root/'merge')
            form = read(target/'ratings-form.json')
            for k, question in read(target/'ballot.json').items():
                form['ratings'][k] = dict(rating=5 if question=='B' else 2, change='影响记录')
            write(root/'answers', form)
            result = results(target, root/'answers', notes)
            self.assertEqual(result['delta'], 1)
            self.assertEqual(result['receipt'], form['receipt'])
            write(root/'stale', dict(form, receipt='另一张问卷'))
            with self.assertRaisesRegex(ValueError, '问卷'):
                results(target, root/'stale', notes)
            import json
            path = target/'owner-map.json'
            data = read(path)
            a, b = data['groups'].values()
            a['keys'], b['keys'] = b['keys'], a['keys']
            path.write_text(json.dumps(data), encoding='utf8')
            with self.assertRaisesRegex(ValueError, '归并'):
                results(target, root/'answers', notes)

    def test_private_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root/'case'
            before = root/'before'
            before.write_text('已想到 b', encoding='utf8')
            write(root/'raw', [dict(id='R', text='测试')])
            for side, letters in [('a','abcf'),('b','adex')]:
                items = [dict(scene='一次', decision=k, left='左',right='右') for k in letters]
                write(root/side, [dict(id='R', items=items, prompt='?', why='w',notes='n')])
            prepare(root/'raw',root/'a',root/'b',target)
            pool(target,before)
            hidden = read(target/'owner-pool.json')
            self.assertEqual(set(hidden), {'text','items'})
            groups = {}
            for i in hidden['items']:
                groups.setdefault(i['decision'], []).append(i['key'])
            self.assertEqual(sorted(groups), list('abcde'))
            write(root/'groups', [dict(keys=keys, question=k, prior='已知' if k=='b' else '')
                                  for k,keys in groups.items()])
            pack(target,root/'groups')
            ballot = read(target/'ballot.json')
            self.assertEqual(len(ballot), 5)
            write(root/'incomplete', {})
            with self.assertRaises(ValueError):
                results(target,root/'incomplete',before)
            write(root/'rates', {i:dict(rating=4 if v!='c' else 3,change='变化') for i,v in ballot.items()})
            report = results(target,root/'rates',before)
            self.assertEqual(report['delta'], 2)
            self.assertEqual(len(report['accepted']['base']), 1)
            self.assertEqual(len(report['prior']), 1)
            before.write_text('changed', encoding='utf8')
            with self.assertRaises(ValueError):
                results(target,root/'rates',before)


if __name__ == '__main__':
    unittest.main()
