"""The shortlist preserves locked decisions and records every declared change."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'
sys.path.insert(0, str(SCRIPTS))
from shortlist import merge


def change(new='N1', **fields):
    return {'in': new, 'familiar': '原项已问发货时间', 'preserve': 'B1 仍决定发货日',
            'difference': '发货日不变时，是否提前通知收件人仍会改变', **fields}


def plan(**fields):
    base = ['B1', 'B2', 'B3', 'B4', 'B5', 'B6']
    return dict(id='配送', base=base, locked={'B1': '决定承诺日期'}, swaps=[], order=base) | fields


class Shortlist(unittest.TestCase):
    def test_anticipated_choice(self):
        from shortlist import audit_forecasts
        p = plan(swaps=[change(out='B1', anticipated=1)],locked={'B2':'关系权利'},
                 order=['B2','N1','B3','B4','B5','B6'])
        r = merge(p)
        f = dict(id='配送',anticipated=['哪天发货'])
        audit_forecasts(p,r,f)
        self.assertEqual(r['anticipated'], {'B1':'哪天发货'})
        with self.assertRaises(ValueError):
            audit_forecasts([p], [r], [dict(f,id='退货')])
        with self.assertRaises(ValueError):
            audit_forecasts(p,r,dict(f,anticipated=[]))
        p['swaps'][0]['anticipated'] = True
        with self.assertRaises(ValueError):
            audit_forecasts(p,r,f)

    def test_from_draft(self):
        from shortlist import render
        row = dict(scene='现场',decision='如何办',left='先等',right='现在办')
        old = dict(id='配送', items=[row, dict(row,decision='如何通知')])
        alt = dict(row,scene='另一种场景',decision='谁能签字')
        p = plan(base=['B1','B2'], order=['N1','B1'], swaps=[change(out='B2', item=alt)])
        r = render([p],[old])[0]
        self.assertEqual(r['items'],[alt,row])
        self.assertEqual(r['first'],dict(id='N1',**alt))
        self.assertEqual(render(p,old),r)
        with self.assertRaises(ValueError):
            render(p, dict(old,items=[row]))
        with self.assertRaises(ValueError):
            render(p, dict(old,id='其他'))
        p['swaps'][0]['item']=row
        with self.assertRaises(ValueError):
            render(p,old)
        del p['swaps'][0]['item']
        with self.assertRaises(ValueError):
            render(p,old)

    def test_keep_and_replace(self):
        order = ['N2', 'B1', 'N1', 'B5', 'B4', 'B6']
        swaps = [change(out='B3'), change('N2', out='B2')]
        before, after = merge([plan(), plan(id='复核', swaps=swaps, order=order)])
        self.assertEqual(before['order'], plan()['base'])
        self.assertEqual(after['order'], order)
        self.assertIn('安全后置', ''.join(after['review']))
        rows = {r['id']: r for r in after['trace']}
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows['B1'], dict(id='B1', action='locked', reason='决定承诺日期'))
        self.assertEqual(rows['B4']['action'], 'kept')
        self.assertEqual(rows['B3']['by'], 'N1')
        self.assertEqual(rows['N1']['out'], 'B3')
        for field in ('familiar', 'preserve', 'difference'):
            self.assertEqual(rows['N1'][field], change()[field])

    def test_fill_vacancies(self):
        result = merge(plan(base=['B1'], swaps=[change(), change('N6', out=None)],
                            order=['N6', 'B1', 'N1']))
        self.assertEqual(result['order'], ['N6', 'B1', 'N1'])
        self.assertIsNone(result['trace'][1]['out'])

    def test_reject_invalid_edits(self):
        bad = {
            'id': [[plan(), plan()], plan(id='')],
            'base': [plan(base=['B1', 'B1']), plan(base=['B1', 'B7'])],
            'locked': [plan(locked={}), plan(locked={'B1': ' '}), plan(locked={'B7': '未知'})],
            '已锁定': [plan(swaps=[change(out='B1')])],
            '空位': [plan(swaps=[change()])],
            'in': [plan(swaps=[change('N7', out='B3')]),
                   plan(swaps=[change(out='B2'), change(out='B3')])],
            'out': [plan(swaps=[change(out='B2'), change('N2', out='B2')])],
            'order': [plan(order=['B2', 'B3', 'B4', 'B5', 'B6']),
                      plan(order=plan()['base'] + ['B1']), plan(order=['N1'] * 6)],
        }
        for message, cases in bad.items():
            for data in cases:
                with self.subTest(data=data), self.assertRaisesRegex(ValueError, message):
                    merge(data)
        for field in ('familiar', 'preserve', 'difference'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                merge(plan(swaps=[change(out='B3', **{field: '  '})]))

    def test_cli(self):
        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / '计划.json', Path(tmp) / '结果.json'
            cmd = [sys.executable, '-I', '-B', '-X', 'utf8', SCRIPTS / 'shortlist.py', src]
            src.write_text(json.dumps(plan()), encoding='utf-8-sig')
            expected = json.loads(subprocess.check_output(cmd))
            self.assertEqual(expected['id'], '配送')
            subprocess.run([*cmd, '--out', dst], check=True)
            self.assertEqual(json.loads(dst.read_bytes()), expected)
            src.write_text(json.dumps(plan(id='另案')), encoding='utf-8')
            run = subprocess.run([*cmd, '--out', dst], capture_output=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(dst.read_bytes()), expected)


if __name__ == '__main__':
    unittest.main()
