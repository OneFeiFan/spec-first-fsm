"""Check attribution, known-rule exclusions and incomplete ballots on invented data."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blind_discovery import read, write, prepare
from blind_owner import pool, pack, results


class Owner(unittest.TestCase):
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
