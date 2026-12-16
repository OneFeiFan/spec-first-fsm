"""Exercise only the overlap inference and evidence-sensitive opening rule."""
import json
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(SKILL / 'scripts'))
from forecast_panel import aggregate, attach
from possibilities import explore
from shortlist import audit_forecasts, protect, render


class Competition(unittest.TestCase):
    def test_partial_guards_and_pair_scope(self):
        data = json.loads((SKILL/'assets/possibilities/vehicles.json').read_text(encoding='utf8'))
        result = explore(data)['competition']
        self.assertEqual(len(result['proposals']), 1)
        p = result['proposals'][0]
        self.assertEqual(p['facts'], {'状况':'空闲', '附近有客人':'是', '保养到期':'是'})
        self.assertEqual([x['result'] for x in p['first_match']], ['乘客收到接车信息', '车从可派名单撤下'])
        self.assertEqual([s['fields'] for s in result['skipped']], [['状况']])
        data['competition']['settled'] = [['回厂保养', '派去接客']]
        self.assertEqual(explore(data)['competition']['status'], 'review')

    def test_no_match_and_assumption(self):
        def item(letter):
            return dict(scene='同一个人', decision=letter, left='等候', right='领取')
        draft = dict(id='S', items=[item(c) for c in 'abcd'])
        forecast, votes = aggregate(draft, [(dict(id='S',anticipated=[k]),dict(id='S',matches={}))
                                            for k in ('甲','乙','丙')])
        guard = dict(id='S', locked={'B2':'关键'}, later=['B1','B3','B4'],
                     contingent={'B3':'额外柜台并非原话要求'})
        def assemble(order, swaps):
            plan = dict(id='S',base=['B1','B2','B3','B4'],locked=guard['locked'],order=order,swaps=swaps)
            result = render(plan,draft)
            protect(plan,result,guard)
            audit_forecasts(plan,result,forecast)
            attach(plan,result,votes)
            return result
        with self.assertRaisesRegex(ValueError, '前三'):
            assemble(['B2','B3','B4','B1'],[])
        with self.assertRaisesRegex(ValueError, '额外结构'):
            assemble(['B3','B1','B4','B2'],[])
        swap = {'in':'N1','item':item('e'),'out':'B3','familiar':'前提未有依据',
                'difference':'同时符合两条规定','preserve':'以后有分柜再核对'}
        with self.assertRaisesRegex(ValueError, '预测'):
            assemble(['B1','B2','N1','B4'],[swap])
        with self.assertRaisesRegex(ValueError, '首要风险'):
            assemble(['B1','B4','B3','B2'],[])
        result = assemble(['B1','B2','B4','B3'],[])
        self.assertEqual(result['items'][-1],item('c'))
        self.assertEqual(result['predictions'],{})


if __name__ == '__main__':
    unittest.main()
