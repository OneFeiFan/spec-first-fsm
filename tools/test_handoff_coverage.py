import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'
sys.path.insert(0, str(SCRIPTS))
from handoff_coverage import attach


class Handoff(unittest.TestCase):
    def setUp(self):
        row = dict(scene='顾客来取琴',decision='是否交付',left='交还',right='暂存')
        self.draft = dict(id='琴行',items=[row,dict(row,decision='谁代领')])
        self.new = dict(row,decision='凭什么确认已取走')
        self.walk = dict(id='琴行',open=self.draft['items']+[self.new])
        self.before = dict(id='琴行',baseline={'B1':1,'B2':2})
        self.extra = dict(id='琴行',added={'N1':3})
        swap = {'in':'N1','out':'B2','item':self.new,'familiar':'谁领','preserve':'后置代领手续',
                'difference':'保留交付记录'}
        self.plan = dict(id='琴行',base=['B1','B2'],locked={'B1':'核对资格'},swaps=[swap],order=['N1','B1'])

    def test_handoff_cli(self):
        with TemporaryDirectory() as folder:
            for name in ('draft','plan','walk','before','extra'):
                (Path(folder) / name).write_text(json.dumps([getattr(self,name)]), encoding='utf8')
            command = [sys.executable,'-I','-B','-X','utf8',str(SCRIPTS / 'shortlist.py'),
                       'plan','--draft','draft','--handoff','walk','before','extra']
            result, = json.loads(subprocess.check_output(command,cwd=folder))
            self.assertEqual(result['items'][0],self.new)
            self.assertEqual(result['handoff']['deferred'], [self.draft['items'][1]])
            self.assertEqual(result['handoff']['gaps'],result['handoff']['deferred'])

    def test_reject_hidden_losses(self):
        for new in ({}, {'N1':True}, {'N2':3}, {'N1':1}, {'N1':4}):
            with self.assertRaises(ValueError):
                attach(self.plan,{},self.walk,self.before,dict(self.extra,added=new))
        with self.assertRaisesRegex(ValueError,'首要'):
            attach(self.plan,{},self.walk,dict(self.before,baseline={'B2':1}),self.extra)


if __name__ == '__main__':
    unittest.main()
