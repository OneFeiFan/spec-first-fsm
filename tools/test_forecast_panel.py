import json
from pathlib import Path
import subprocess
import sys
import unittest
from tempfile import TemporaryDirectory

SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'
sys.path.insert(0, str(SCRIPTS))
from forecast_panel import aggregate


def record(first, field, last):
    return dict(id='琴行', anticipated=[first, last]), dict(id='琴行', matches={field:[1, first]})


class Panel(unittest.TestCase):
    def setUp(self):
        self.draft = dict(id='琴行', items=[{'scene':'修好'}, {'scene':'领琴'}, {'scene':'领取以后'}])
        self.one = record('凭什么放行', 'B2', '地点')
        self.two = record('要什么单据才能领琴', 'B2', '日期')
        self.three = record('如何认定修好了', 'B1', '保管')

    def test_links(self):
        guesses, report = aggregate(self.draft, [self.one, self.two, self.three])
        row, = report['cases']
        self.assertEqual(row['majority'], ['B2'])
        self.assertEqual(row['forecast_index'], {'B2':1, 'B1':2})
        self.assertEqual(row['votes'], {'B2':2, 'B1':1, 'B3':0})
        self.assertIn('凭什么放行', guesses['anticipated'][0])
        self.assertNotIn('地点', guesses['anticipated'][0])

    def test_rejections(self):
        for other in [self.one, (self.two[0],dict(self.two[1],id='别的事')),
                      (self.two[0],dict(self.two[1],matches={'B1':[1,'a'],'B3':[1,'b']})),
                      (self.two[0],dict(self.two[1],matches={'B4':[1,'a']})),
                      (self.two[0],dict(self.two[1],matches={'B1':[True,'a']}))]:
            with self.assertRaises(ValueError):
                aggregate(self.draft, [self.one,other])

    def test_cli(self):
        with TemporaryDirectory() as root:
            folder = Path(root)
            cmd = [sys.executable, '-I', '-B', '-X', 'utf8', str(SCRIPTS/'forecast_panel.py'),
                   'draft', '--out', 'new']
            def save(name, data):
                (folder/name).write_text(json.dumps([data]),encoding='utf8')
                return name
            save('draft', self.draft)
            for tag, (before, links) in enumerate((self.one,self.two)):
                cmd += ['--reader',save(f'f{tag}',before),save(f'm{tag}',links)]
            subprocess.run(cmd, cwd=root, check=True)
            rec = json.loads((folder/'new/forecast.json').read_text('utf8'))
            self.assertEqual(rec[0]['id'],'琴行')
            self.assertEqual(len(rec[0]['anticipated']),1)


if __name__ == '__main__':
    unittest.main()
