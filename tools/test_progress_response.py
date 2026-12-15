"""Progress is a response to every activation, independently of global halt."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from progress_oracle import _case
try:
    import z3
except ImportError:
    z3=None
else:
    import progress_check as pc


def response(graph,where='A',choice='many'):
    m=_case('approval',('S',),graph,choice)[0]
    m['sources']['Goal'].update(text='每次进入 A，此后沿每条允许的路都能到达 F。',requires=['inevitable'])
    m['goals']['Finish'].update(kind='progress',require='inevitable',control=[],where=['eq','$node',where])
    return m


@unittest.skipUnless(z3,'需 Z3')
class Response(unittest.TestCase):
    def test_bad_hint_falls_back_but_never_replaces_a_certificate(self):
        m=_case('changed_graph',('Q',),{'Q':('Q','F'),'F':('Q',)})[0]
        hint=dict(node=[1,0])
        for rounds,expected in [(0,'disabled'),(3,'rejected_hint')]:
            r=pc.analyze(m,'Finish',hint=hint,rounds=rounds)
            self.assertEqual(r['rank_search']['status'],expected)
            self.assertEqual(r['status'],'counterexample',r.get('reason'))
            self.assertEqual(r['verification']['reason'],'cycle')
        r=pc.analyze(m,'Finish',certificate=dict(exclude=[],rank=hint),hint=hint)
        self.assertEqual(r['status'],'unknown')
        self.assertIn('不下降',r['reason'])
        self.assertEqual(r['search'],{})

    def test_valid_progress_despite_flat_hint(self):
        m=_case('almost_done',('Q',),{'Q':('F',),'F':('Q',)})[0]
        r=pc.analyze(m,'Finish',hint=dict(node=[0,0]))
        self.assertEqual(r['rank_search']['status'],'rejected_hint')
        self.assertEqual(r['verification']['method'],'snapshot')
        self.assertEqual(r['status'],'proved')

    def test_step_limit_is_local_to_each_obligation(self):
        m=response(dict(S=('F',),F=('S',)),where='S')
        r=pc.analyze(m,'Finish',hint=dict(node=[1,0]))
        self.assertEqual(r['status'],'proved')
        self.assertIn('每次从尚未办完的触发点到下次达标最多 1 步',pc.report(m,r))
        self.assertIn('不限制达标以后',pc.report(m,r))

    def test_inconsistent_start_independent_of_open_branch(self):
        m=_case('raw_init_open',('S','F'),{'S':('S',),'F':()})[0]
        m['invariants']['NoF']={'from':['Graph'],'test':['ne','$node','F']}
        m['operations']['step'][1]['decision']='open'
        found=pc.analyze(m)
        self.assertEqual(found['status'],'invalid_model')
        self.assertEqual(found['coverage']['contract'],'not_checked')
        self.assertEqual(found['evidence']['trace'],dict(initial=dict(node='F'),steps=[]))
        self.assertIn('Rule_F_0',pc.report(m,found))
        verified=pc.analyze(m,'Finish',certificate=found['evidence'])
        self.assertEqual(verified['verification'],dict(reason='invariant',steps=0,violated=['NoF']))
        self.assertIn('NoF',pc.report(m,verified))
        other=dict(trace=dict(initial=dict(node='S'),steps=[]))
        self.assertEqual(pc.analyze(m,'Finish',certificate=other)['status'],'unknown')

    def test_empty_path_needs_closed_rules_for_deadlock(self):
        m=_case('raw_no_step',('S',),{'S':(),'F':()})[0]
        m['operations']['step'][0]['decision']='open'
        trace=dict(trace=dict(initial=dict(node='S'),steps=[]))
        result=pc.analyze(m,'Finish',certificate=trace)
        self.assertEqual(result['status'],'unknown')
        self.assertIn('Rule_S_0',result['reason'])
        m['operations']['step'][0]['decision']='deny'
        closed=pc.analyze(m,'Finish',certificate=trace)
        self.assertEqual(closed['coverage']['contract'],'checked')
        self.assertEqual(closed['verification']['reason'],'stuck')

    def test_safe_service_can_loop_and_respond_repeatedly(self):
        m=response(dict(S=('S','A'),A=('F',),F=('A','D'),D=()))
        r=pc.analyze(m,'Finish',rounds=0)
        self.assertEqual(r['status'],'proved',r.get('reason'))
        self.assertEqual(r['verification']['trigger'],'witnessed')
        self.assertIn('trace',r['evidence']['trigger'])
        forged=deepcopy(r['evidence'])
        forged['trigger']['trace']['steps']=[]
        self.assertEqual(pc.analyze(m,'Finish',certificate=forged)['status'],'unknown')

    def test_second_activation_can_fail_even_after_target(self):
        m=response(dict(S=('F',),F=('A',),A=('B',),B=('B',)))
        r=pc.analyze(m,'Finish')
        self.assertEqual(r['status'],'counterexample',r.get('reason'))
        self.assertEqual((r['verification']['reason'],r['verification']['start']),('cycle',2))

    def test_no_obligation_until_trigger(self):
        m=response(dict(S=('S','D'),D=(),A=('F',),F=()))
        r=pc.analyze(m,'Finish',rounds=0)
        self.assertEqual(r['status'],'conditional',r.get('reason'))
        self.assertEqual(r['verification']['trigger'],'excluded')
        self.assertTrue(r['warnings'])

    def test_stuck_after_a_trigger(self):
        m=response(dict(S=('S','A'),A=('B',),B=('F','D'),D=(),F=()),choice='context')
        r=pc.analyze(m,'Finish')
        self.assertEqual(r['status'],'counterexample')
        self.assertEqual(r['verification']['reason'],'stuck')
        self.assertEqual(r['verification']['start'],1)

    def test_forged_rank_and_cycle(self):
        m=response(dict(S=('A',),A=('F',),F=()))
        for evidence in (dict(exclude=[],rank=dict(node=[2,0,1])),
                         dict(exclude=[],rank=dict(node=[True,1,0])),
                         dict(exclude=[dict(node='S')]),
                         dict(trace=dict(initial=dict(node='S'),steps=[]))):
            with self.subTest(e=evidence):
                self.assertEqual(pc.analyze(m,None,certificate=evidence)['status'],'unknown')
        m=response(dict(S=('A',),A=('A',),F=()))
        self.assertEqual(pc.analyze(m,None,certificate=dict(exclude=[]))['status'],'unknown')

    def test_invariant_failure_is_not_progress_failure(self):
        m=response(dict(S=('A',),A=('F',),F=()))
        m['invariants']['NoA']={'from':['Graph'],'test':['ne','$node','A']}
        r=pc.analyze(m,'Finish')
        self.assertEqual(r['status'],'invalid_model')
        self.assertEqual(r['verification']['violated'],['NoA'])

    def test_empty_target_exposes_zero_step_stuck(self):
        m=_case('empty',('F',),{'F':()})[0]
        m['goals']['Finish']['target']=False
        r=pc.analyze(m,'Finish')
        self.assertEqual(r['status'],'counterexample')
        self.assertEqual(r['verification'],dict(reason='stuck',start=0,steps=0))

    def test_cut_generated_only_at_first_bad_state(self):
        m=_case('bad_init',('F',),{'F':('F',)})[0]
        m['invariants']['Bad']=dict(test=False,**{'from':['Graph']})
        r=pc.analyze(m,'Finish',rounds=3)
        self.assertEqual(r['status'],'invalid_model')
        self.assertFalse(r['evidence']['trace']['steps'])
        wrong=deepcopy(r['evidence'])
        wrong['trace']['steps'].append(dict(op='step',rule='Rule_F_0',after=dict(node='F'),context={}))
        self.assertEqual(pc.analyze(m,'Finish',certificate=wrong)['status'],'unknown')
        self.assertEqual(len(wrong['trace']['steps']),1)

    def test_context_strings_and_clashing_variable_names(self):
        m=response(dict(S=('A',),A=('F',),F=()),choice='context')
        m['state']['monitor_saved']=[True,False]
        m['context']['route']=['S','alternate']
        for rule in m['operations']['step']:
            rule['when'][-1][-1]=m['context']['route'][rule['when'][-1][-1]]
        self.assertEqual(pc.analyze(m,'Finish',rounds=0)['status'],'proved')


if __name__=='__main__':
    unittest.main(verbosity=2)
