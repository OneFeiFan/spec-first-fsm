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

    def test_bind_votes_to_choice(self):
        from forecast_panel import attach
        from shortlist import render, audit_forecasts
        row = dict(scene='代领人到店',decision='是否放行',left='交还',right='暂存')
        draft = dict(id='琴行',items=[dict(row,decision='签收方式'),row])
        alternative = dict(row,decision='一次能否只取一件')
        swap = dict(out='B2', **{'in':'N1'}, item=alternative, anticipated=1,
                    familiar='领琴凭据', preserve='保留核对取件资格', difference='部分交付')
        plan = dict(id='琴行',base=['B1','B2'],locked={'B1':'需要签收'},
                    order=['N1','B1'],swaps=[swap])
        forecast, votes = aggregate(draft,[self.one,self.two,self.three])
        result = render(plan,draft)
        audit_forecasts(plan,result,forecast)
        attach(plan,result,votes)
        self.assertEqual(len(result['predictions']['B2']),2)
        swap['anticipated'] = 2
        audit_forecasts(plan,result,forecast)
        with self.assertRaises(ValueError):
            attach(plan,result,votes)
        with self.assertRaises(ValueError):
            attach(plan,dict(result,draft_hash='modified'),votes)

    def test_defer_display_only(self):
        row = dict(scene='第七行已经做完',decision='标记哪个数字',left='完成7',right='接着做8')
        draft = dict(id='进度',items=[dict(row,decision='何时算完成'),row])
        swap = {'in':'N1','out':'B2','item':dict(row,scene='发现第七行做错了',decision='进度是否退回',
                left='撤销第七行',right='留在原处修正'),'familiar':'只有显示差异',
                'preserve':'两种提示都从8开始','difference':'返工时从哪开始'}
        plan = dict(id='进度',base=['B1','B2'],locked={'B1':'完成条件'},order=['N1','B1'],swaps=[swap])
        guard = dict(id='进度',locked={'B1':'完成条件'},later=['B2'],cosmetic={'B2':'两边都从第八行开始'})
        votes = [(dict(id='进度',anticipated=[s]),dict(id='进度',matches={})) for s in ('谁记','记到哪')]
        before, panel = aggregate(draft,votes)
        with TemporaryDirectory() as folder:
            cmd=[sys.executable,'-B','-I','-X','utf8',str(SCRIPTS/'shortlist.py'),'plan','--draft','draft',
                 '--forecast','forecast','--votes','votes']
            for key,data in [('plan',plan),('draft',draft),('guard',guard),('forecast',before),('votes',panel)]:
                (Path(folder)/key).write_text(json.dumps(data),encoding='utf8')
            run = lambda more: subprocess.run(cmd+more,cwd=folder,capture_output=True)
            self.assertNotEqual(run([]).returncode,0)
            ok = run(['--protect','guard'])
            self.assertEqual(ok.returncode,0,ok.stderr)
            report = json.loads(ok.stdout)
            self.assertEqual(report['cosmetic'],guard['cosmetic'])
            self.assertFalse(report['predictions'] or report['anticipated'])
            self.assertNotEqual(run(['--protect','guard','--majority']).returncode,0)
            guard['cosmetic']={'B1':'不能动'}
            (Path(folder)/'guard').write_text(json.dumps(guard),encoding='utf8')
            self.assertNotEqual(run(['--protect','guard']).returncode,0)

    def test_majority_cli(self):
        row = dict(scene='顾客到店',decision='谁领',left='本人',right='代领人')
        draft = dict(id='琴行',items=[dict(row,decision='签收'),row])
        swap = {'in':'N1','out':'B2','item':dict(row,scene='代领人持原单'), 'anticipated':1,
                'familiar':'代领', 'preserve':'交付对象', 'difference':'有没有原单'}
        plan = dict(id='琴行',base=['B1','B2'],locked={'B1':'签收'},order=['N1','B1'],swaps=[swap])
        with TemporaryDirectory() as root:
            cmd = [sys.executable, '-I', '-B', '-X', 'utf8', str(SCRIPTS/'shortlist.py'),
                   'plan','--draft','draft','--forecast','before','--votes','votes','--majority']
            for counts in ([self.one,self.two,self.three],[self.one,self.three]):
                before, votes = aggregate(draft,counts)
                # B2 has a tied vote when two readers participated. Use its real index.
                swap['anticipated'] = votes['cases'][0]['forecast_index']['B2']
                for k, v in [('draft',draft),('votes',votes),('before',before),('plan',plan)]:
                    (Path(root)/k).write_text(json.dumps(v),encoding='utf8')
                result = subprocess.run(cmd, cwd=root, capture_output=True)
                if len(counts)==3:
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertEqual(json.loads(result.stdout)['first']['id'],'N1')
                else:
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('未获过半',result.stderr.decode('utf8'))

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
