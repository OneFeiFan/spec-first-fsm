"""Explicit general statements, unresolved exceptions, and a cap on exploratory questions."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
import interview
from test_permission_session import make,answer
from permission_families import size,permitted
from premises import Budget

NOTE='只要有章并且有凭条并且有签字就能领取。如果没有章并且没有凭条并且没有签字就不能领取。'


class General(unittest.TestCase):
    def test_detached_questions_cannot_discard_policies(self):
        m,r=make('只要有票并且有章就能进门。')
        d=interview.start(m,r,Budget())
        for original in ['只有有票才能进门。\n！？','?！\n只有有票才能进门。','只有有票才能进门。\r\n；?']:
            interrupted=answer(m,r,d,'general',original)
            self.assertEqual((interrupted['status'],interrupted['left']),('review',d['left']))
            _,stopped=make(original)
            self.assertEqual(stopped['status'],'manual')

    def test_action_name_is_not_a_revision(self):
        m,r=make('只要有票就能重新选座。')
        d=interview.start(m,r,Budget())
        for text,meaning,origin,status in [('允许重新选座','yes','user','same'),
                                           ('允许重新选座','no','user','review'),
                                           ('允许重新选座','yes','reported','review'),
                                           ('我改成允许重新选座','yes','user','review')]:
            self.assertEqual(answer(m,r,d,meaning,text,origin)['status'],status)

    def test_early_success_or_unknown_vs_root_budget(self):
        m,r=make('只要有票并且有章就能进门。')
        d=interview.start(m,r,Budget())
        reply=dict(interview.answer_card(d),quote='只有有票才能进门。',origin='user',
                   meaning='general',why='核实必要前提')
        short=interview.continue_with(m,r,d,reply,Budget(work=1))
        self.assertEqual(short['status'],'unknown')
        self.assertEqual(short['left'],d['left'])
        self.assertEqual(short['history'][0]['quote'],reply['quote'])
        self.assertIsNone(short['shown'])
        one=interview.start(m,r,Budget(),mode='rules',max_cost=1)
        ok=answer(m,r,one,'yes','1')
        self.assertEqual((ok['status'],ok['spent']),('same',1))
        self.assertFalse(ok['plan']['initial_bound_fits'])

    @classmethod
    def setUpClass(cls):
        cls.m,cls.r=make(NOTE)

    def test_a_volunteered_law_applies_only_where_it_decides(self):
        m,r=self.m,self.r
        d=interview.start(m,r,Budget())
        op=r['facts'][0]
        self.assertEqual(d['shown']['prompt']['row'],1)
        first=answer(m,r,d,'general','只要'+op+'就能领取。')
        self.assertEqual(first['plan']['remaining'],8)
        self.assertEqual(first['plan']['worst_cost'],3)
        self.assertEqual([c['row'] for c in first['history'][0]['changes']],[1,3,5])
        # A second volunteered *necessary* condition rules out the other cases.
        final=answer(m,r,first,'general','只有'+op+'才能领取。')
        self.assertEqual(final['status'],'same')
        self.assertEqual(final['result'],[0,1,0,1,0,1,0,1])
        self.assertFalse(final['adopted'] or final['frozen'])
        self.assertEqual(final['spent'],2)

    def test_no_silent_relabel_or_new_condition(self):
        m,r=self.m,self.r
        d=interview.start(m,r,Budget())
        token=r['facts'][0]
        for original,label,origin in [
            ('只要'+token+'就能领取。','yes','user'),
            ('只要'+token+'就能领取。','general','reported'),
            ('只要'+token+'就能领取。还有其他条件。','general','user'),
            ('只要有通行证就能领取。','general','user'),
            ('只要'+token+'就不能领取。','general','user'),
            ('只要'+token+'就能让其他人领取。','general','user'),
            ('只要'+r['facts'][1]+'就能领取。','general','user'),
            ('只要'+token+'就能领取么','general','user')]:
            child=answer(m,r,d,label,original,origin=origin)
            self.assertEqual(child['status'],'review',original)
            self.assertEqual(child['left'],d['left'])

    def test_negative_generalization_does_not_determine_a_named_fact(self):
        m,r=self.m,self.r
        d=interview.start(m,r,Budget(),mode='rules')
        self.assertEqual(d['shown']['prompt']['scope'],'general')
        e=answer(m,r,d,'no','有例外')
        self.assertEqual(size(e['left']),56)
        self.assertEqual(permitted(e['left']),permitted(d['left']))
        self.assertTrue(e['history'][0]['unspecified_exception'])
        self.assertEqual(e['shown']['prompt']['scope'],'point')
        self.assertEqual(e['plan']['clear_answer_bound'],7)
        self.assertEqual(answer(m,r,d,'no','应该有例外')['status'],'review')
        self.assertEqual(answer(m,r,d,'defer','先不定')['status'],'blocked')
        self.assertEqual(answer(m,r,d,'no','有例外',origin='uncertain')['status'],'review')
        another=answer(m,r,e,'no','有例外')
        self.assertEqual(another['status'],'review')

    def test_cap_at_or_below_scalar_depth(self):
        m,r=self.m,self.r
        d=interview.start(m,r,Budget(),mode='rules',max_cost=6)
        self.assertEqual(d['shown']['prompt']['scope'],'point')
        d=interview.start(m,r,Budget(),mode='rules',max_cost=1)
        self.assertFalse(d['plan']['initial_bound_fits'])
        child=answer(m,r,d,'yes','1')
        self.assertEqual((child['status'],size(child['left'])),('unknown',8))
        self.assertEqual(child['history'][0]['remaining'],8)
        self.assertIsNone(child['shown'])

    def test_joint_optimization_vs_a_concrete_policy(self):
        # Do not assume all combinations of permission bits are possible.
        m,r=make(NOTE+'只有能领取才能转交。只有能转交才能领取。')
        d=interview.start(m,r,Budget(),mode='rules')
        self.assertEqual(size(d['left']),64)
        for _ in range(2):
            self.assertEqual(d['shown']['prompt']['scope'],'general')
            d=answer(m,r,d,'yes','1',origin='exercise')
        self.assertEqual(d['result'],[0,3,0,3,0,3,0,3])
        self.assertEqual(d['status'],'same')


if __name__=='__main__':
    unittest.main(verbosity=2)
