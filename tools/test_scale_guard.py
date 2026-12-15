"""Scene and Boolean evidence must stay consistent across scale changes."""
from copy import deepcopy
import itertools
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from reconcile import reconcile,Budget,Limit
from scale_guard import bounds,parse_term
from spec_only import digest


def print_job():
    name='请把图稿缩到一半，原稿四边各加三毫米。'
    question=dict(scene='假设在纸面上量每一边加的长度。',ask='缩印时加的部分要一起缩吗？',
                  yes='一起缩，每边多一点五毫米。',no='纸面上仍然加三毫米。',risk=2,test='$reduce',
                  measure=dict(observe=['paper'],shared=[],options=[
                      [['ratio','paper','source','1/2']],[['ratio','paper','source',1]]]))
    return dict(data=dict(id='paper',opening=name,turns=[]),
                axes=dict(reduce='附带部分跟着图稿缩小',fixed='原稿加三毫米'),rules=[],
                questions=dict(trim=question),
                scale=dict(fields=dict(source=dict(name='原稿每边多出的部分',unit='毫米',dimension='长度'),
                                       paper=dict(name='纸面每边多出的部分',unit='毫米',dimension='长度')),
                           links=dict(fixed=['eq','source',3]),
                           facts=[dict(id='margin',status='given',turn='opening',quote='原稿四边各加三毫米',
                                       term=['eq','source',3])]))


def run(m,old=None):
    r=reconcile(m,Budget(),old)
    r['seal']=digest(r)
    return r


class Scale(unittest.TestCase):
    def test_new_scene_reject_wrong_conversion(self):
        m=print_job()
        alt=deepcopy(m['questions']['trim'])
        alt['measure'].update(shared=[['ratio','paper','source','0.5']],
                              options=[[['eq','source',3]],[['eq','paper',3]]])
        alt.update(test='$fixed',yes='原稿仍加三毫米',no='改成原稿加六毫米')
        m['questions']['change']=alt
        r=run(m)
        self.assertEqual(r['ask'],['trim'])
        self.assertEqual(r['world_count'],2)
        self.assertTrue(all(x['fixed'] for x in r['decisions']['trim']['opposites']))
        self.assertEqual(r['scale']['questions']['trim']['sides'][0]['derived']['ranges']['paper'],['3/2']*2)
        mark=r['scale']['questions']['change']
        self.assertEqual(mark['status'],'incompatible')
        self.assertEqual(mark['sides'][1]['derived']['conflict'],['margin','scene.1','side2.1'])
        self.assertNotIn('answer',r['decisions']['change'])

    def test_reference_is_reversed(self):
        m=print_job()
        m['data']['opening']='图稿缩小，纸面四边最终都要加三毫米。'
        m['scale']['facts'][0].update(quote='纸面四边最终都要加三毫米',term=['eq','paper',3])
        q=m['questions']['trim']
        q['measure']['observe']=['source']
        q.update(scene='假定可以调整原稿。',ask='原稿加多少？',yes='六毫米',no='三毫米')
        r=run(m)
        self.assertEqual(r['ask'],['trim'])
        self.assertEqual(r['decisions']['trim']['opposites'],
                         [dict(fixed=False,reduce=True),dict(fixed=True,reduce=False)])
        q['when']='$fixed'
        # Both numerical options by themselves are feasible. Linking the
        # scene to a Boolean readout rejects the first one.
        r=run(m)
        self.assertFalse(r['ask'])
        self.assertFalse(r['decisions']['trim']['inspection']['results'][0]['feasible'])
        self.assertNotIn('answer',r['decisions']['trim'])

    def test_change_and_uncertain_replacement(self):
        m=print_job()
        before=run(deepcopy(m))
        m['data']['turns'].append(dict(id='new',question='改多少？',reply='改成原稿每边四毫米。'))
        m['scale']['facts'].append(dict(id='new',turn='new',quote='改成原稿每边四毫米',status='given',
                                        replaces='margin',term=['eq','source',4]))
        r=run(m,before)
        self.assertEqual(r['scale']['replaced'],dict(margin='new'))
        self.assertTrue(all(not x['fixed'] for x in r['decisions']['trim']['opposites']))
        m['scale']['facts'][-1]['status']='interpretation'
        with self.assertRaisesRegex(ValueError,'解释'):
            run(m,before)
        m['scale']['facts'][-1]['status']='given'
        m['data']['turns'][0]['reply']+='对吗？'
        with self.assertRaisesRegex(ValueError,'疑问'):
            run(m,before)

    def test_distinguish_assumed_given_and_missing(self):
        m=print_job()
        m['scale']['facts'].append(dict(id='size',turn='opening',status='interpretation',
                                        quote='缩到一半',term=['eq','paper','1.5']))
        r=run(m)
        self.assertFalse(r['ask'])
        self.assertEqual(r['decisions']['trim']['measure'],'check_interpretation')
        m['scale']['facts'][1]['term']=['ge','source',7]
        r=run(m)
        self.assertEqual(r['status'],'review')
        self.assertEqual(r['scale_assumption_conflict'],['margin','size'])
        m['scale']['facts'][1]['status']='given'
        r=run(m)
        self.assertEqual((r['status'],r['scale_core']),('conflict',['margin','size']))
        m['scale']['facts']=[]
        r=run(m)
        self.assertEqual(r['decisions']['trim']['measure'],'undetermined')
        self.assertFalse(r['ask'])

    def test_pause_and_resume(self):
        m=print_job()
        m['data']['turns'].append(dict(id='next',question='纸面呢？',reply='纸面先不定。'))
        m['scale']['facts'].append(dict(id='later',status='defer',turn='next',quote='纸面先不定',field='paper'))
        held=run(deepcopy(m))
        self.assertEqual(held['decisions']['trim']['status'],'deferred')
        m['data']['turns'].append(dict(id='now',question='有补充吗？',reply='不要取消暂缓。'))
        row=dict(id='now',status='withdraw',turn='now',quote='取消暂缓',replaces='later')
        m['scale']['facts'].append(row)
        with self.assertRaisesRegex(ValueError,'暂缓'):
            run(m,held)
        row['quote']=m['data']['turns'][-1]['reply']='我撤销暂缓。'
        released=run(m,held)
        self.assertEqual(released['reopened'],['trim'])

    def test_readout_joint_truth(self):
        # x in [0,3], y=2x. These probes cover every elementary open interval
        # and singleton induced by the four readouts.
        from fractions import Fraction as F
        probes=[F(i,2) for i in range(7)]
        domain={k:dict(dimension='d') for k in ['x','y']}
        terms=[('le','x',F(3)),('ratio','y','x',F(2))]
        tests=[('eq','x',F(1)),('le','x',F(1)),('ge','y',F(2)),('le','y',F(4))]
        truth={(x==1,x<=1,2*x>=2,2*x<=4) for x in probes}
        for bits in itertools.product([True,False],repeat=4):
            keep=[(*t,v) for t,v in zip(tests,bits)]
            self.assertEqual(bounds(domain,terms,Budget(),decisions=keep) is not None,bits in truth,bits)

    def test_collectively_impossible_interpretation(self):
        m=print_job()
        sc=m['scale']
        m['axes'].pop('fixed')
        sc['links']=dict(reduce=['ge','source',2])
        sc['facts']=[dict(id='same',status='interpretation',turn='opening',quote='缩到一半',
                          term=['ratio','paper','source',1])]
        q=m['questions']['trim']
        q['measure'].update(options=[[['eq','paper',1]],[['eq','paper',2]]])
        r=run(m)
        self.assertFalse(r['ask'])
        self.assertEqual(r['decisions']['trim']['measure'],'no_joint_interpretation')
        q['measure']['options'][1]=[['eq','paper',0]]
        r=run(m)
        self.assertEqual(r['decisions']['trim']['conditional'],dict(value=False,basis=['@scale.assumed']))

    def test_boolean_pause_must_not_be_undone_by_an_unrelated_turn(self):
        m=print_job()
        m['data']['turns']=[dict(id='t',question='怎么处理？',reply='缩印的事先放一放。')]
        m['rules']=[dict(id='r',basis=[dict(turn='t',quote='缩印的事先放一放')],status='defer',test='$reduce')]
        held=run(deepcopy(m))
        self.assertEqual(held['decisions']['trim']['status'],'deferred')
        m['data']['turns'].append(dict(id='b',question='有补充吗？',reply='文件存在。'))
        update=dict(id='u',test='$reduce',status='withdraw',replaces=['r'],basis=[dict(turn='b',quote='文件存在。')])
        m['rules'].append(update)
        with self.assertRaisesRegex(ValueError,'暂缓'):
            run(m,held)
        update['basis'][0]['quote']=m['data']['turns'][-1]['reply']='取消暂缓。'
        self.assertEqual(run(m,held)['reopened'],['trim'])

    def test_scene_withdrawn_and_slow_context_disallowed(self):
        import json
        path=Path(__file__).resolve().parents[1]/'spec-first-fsm/assets/induction/recording.json'
        m=json.loads(path.read_text('utf8'))
        m['data']['turns'].extend([
            dict(id='x',question='更正什么？',reply='撤回上一条要求。'),
            dict(id='y',question='两侧慢放吗？',reply='附带部分不放慢。')])
        m['scale']['facts'].append(dict(id='x',turn='x',quote='撤回上一条要求。',status='withdraw',replaces='five'))
        m['rules']=[dict(id='plain',test=['not','$also'],status='given',basis=[dict(turn='y',quote='附带部分不放慢')])]
        r=run(m)
        self.assertFalse(r['ask'])
        self.assertEqual(r['decisions']['shorten']['inspection']['scenario'],0)

    def test_dimension_exact_input_and_budget(self):
        m=print_job()
        for k in [True,0.5,0,-1,'1/0',' 1','1e1000']:
            with self.assertRaises(ValueError):
                parse_term(m['scale']['fields'],['ratio','paper','source',k])
        with self.assertRaises(Limit):
            reconcile(m,Budget(1))
        m['scale']['fields']['paper']['dimension']='时间'
        with self.assertRaisesRegex(ValueError,'量纲'):
            run(m)


if __name__=='__main__':
    unittest.main(verbosity=2)
