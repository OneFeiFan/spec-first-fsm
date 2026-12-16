"""New, mixed, blocked and indivisible contrasts."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from contrast import read
from possibilities import brief, explore


class Separation(unittest.TestCase):
    def setUp(self):
        self.data = read(Path(__file__).resolve().parents[1]/'spec-first-fsm/assets/possibilities/versions.json')
        self.c = self.data['contrast']

    def exclude(self, choices):
        quote = '这次不能这样交付。'
        self.data['source'] += quote
        self.c['exclude'] = [dict(quote=quote, when=case) for case in choices]

    def test_cross(self):
        report = explore(self.data)
        r = report['contrast']
        self.assertEqual(len(r['variants']),4)
        self.assertEqual(r['variants']['01'],{'曲目数':'清单算一首','要交的版本':'两版都交'})
        self.assertEqual(len(r['pairs']),2)
        self.assertEqual(r['space']['effects'],4)
        self.assertIn('只让',brief(report))
        self.exclude([r['variants']['01'],r['variants']['10']])
        other = explore(self.data)['contrast']
        self.assertEqual(other['status'],'linked')
        self.assertEqual(other['pairs'],{})

    def test_conflict_and_shared(self):
        self.exclude([{'曲目数':'清单算一首'}])
        self.assertEqual(explore(self.data)['contrast']['status'],'conflict')
        self.c['exclude'][0]['quote'] = '不在原话'
        with self.assertRaises(ValueError):
            explore(self.data)
        self.c.pop('exclude')
        self.c['left']['曲目数']=self.c['right']['曲目数']
        self.assertEqual(explore(self.data)['contrast']['status'],'review')


if __name__ == '__main__':
    unittest.main()
