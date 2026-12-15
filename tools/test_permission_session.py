"""Controlled sentence handling and a compressed successive-answer protocol."""
import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]/'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from permissions import infer,one
from permission_session import size
import interview
from premises import Budget
from spec_only import digest


def make(text):
    m={'source':text}
    r=infer(text,Budget(),support=True)
    return m,dict(r,format='permission-text-1')


def answer(m,r,d,label,text,origin='user'):
    return interview.continue_with(m,r,d,dict(interview.answer_card(d),
        meaning=label,quote=text,origin=origin,why='只处理这一种情况'),Budget())


class Source(unittest.TestCase):
    def test_does_not_treat_a_challenge_as_a_rule(self):
        for note in ['有票就能入场么。没有票就不能入场么。','有票就能入场对不对',
                     '我不认为有预约就能入场。','不是有预约就能入场。','谁规定有票就能入场',
                     ' 我不 确\t定有预约就能进场。','有预约就能进场待定','有预约就能进场还没拍板。',
                     '有预约就能进场这条作废。','有预约就能进场这一条暂不采纳。','难道有预约就能进场']:
            m,r=make(note)
            self.assertEqual(r['status'],'manual',note)
            self.assertIsNone(one(r))
            for part in r['manual']:
                self.assertEqual(note[part['start']:part['end']],part['quote'])
            with self.assertRaises(ValueError):
                interview.start(m,r,Budget())

    def test_simple_negative_fact_is_not_a_denial_of_the_whole_rule(self):
        m,r=make('只要不是会员就能体验。如果是会员就不能体验。')
        self.assertEqual(r['status'],'same_here')
        d=interview.start(m,r,Budget())
        self.assertEqual((d['status'],d['spent'],size(d['left'])),('same',0,1))
        self.assertFalse(d['adopted'])

    def test_first_lookup_changes_one_row_only(self):
        m,r=make('只有有预约才能进场。只有有票才能领扇子。')
        d=interview.start(m,r,Budget())
        self.assertEqual(size(d['left']),16)
        row=d['shown']['prompt']['row']
        child=answer(m,r,d,'yes','1')
        self.assertEqual(size(child['left']),8)
        self.assertEqual([i for i,(a,b) in enumerate(zip(d['left'],child['left'])) if a!=b],[row])
        self.assertEqual(child['plan']['worst_cost'],d['plan']['worst_cost']-1)
        later=answer(m,r,child,'no','2')
        self.assertEqual(size(later['left']),4)
        self.assertEqual(size(d['left']),16)
        self.assertFalse(later['frozen'])

    def test_coupled_action_and_unscoped_replies(self):
        m,r=make('只有能取号才能进厅。只有能进厅才能取号。')
        d=interview.start(m,r,Budget())
        self.assertIn('牵涉',interview.render(m,d))
        correct=answer(m,r,d,'yes',d['shown']['prompt']['yes'],origin='exercise')
        self.assertEqual((correct['status'],correct['result']),('same',[3]))
        self.assertIn('模拟',interview.render(m,correct))
        held=answer(m,r,d,'defer','这件事先不定')
        self.assertEqual((held['status'],held['left']),('blocked',d['left']))
        self.assertIn('暂缓',interview.render(m,held))
        for value in ['1，其他时候也都可以','这次可以，下次不可以','应该是 1 吧']:
            child=answer(m,r,d,'yes',value)
            self.assertEqual(child['status'],'review')
            self.assertEqual(child['left'],d['left'])

    def test_budget_does_not_allocate_or_auto_accept_all_policies(self):
        m,r=make('只要有车票并且有站台票并且有月票并且有团体票并且有通票就能进站。')
        d=interview.start(m,r,Budget(),capacity=32,max_cost=30)
        self.assertEqual(d['status'],'unknown')
        self.assertEqual(d['plan']['minimum_required'],31)
        self.assertEqual((len(d['left']),size(d['left'])),(32,2**31))
        self.assertFalse(d['adopted'] or d['frozen'] or d['shown'])


if __name__=='__main__':
    unittest.main(verbosity=2)
