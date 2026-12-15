"""Observed input is not an answer. Hidden IDs cannot distinguish visible questions."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from test_interview import respond,ticket,equality
import attribute_explore
import learn_rules
from interview import start,render,reword,answer_card
from premises import Budget
from question_sources import scene
from reply_review import tentative_quote


def two_rooms(first,second):
    return dict(source='从东门或西门进来。没进来直接申请不受理。',facts=dict(x='在东门',y='在西门'),initial=[],
                actions={
                  'east':dict(text=first,anchor='东门',set=['x'],clear=['y'],fixed=True),
                  'west':dict(text=second,anchor='西门',set=['y'],clear=['x'],fixed=True),
                  'apply':dict(text='申请',anchor='申请',set=[],clear=[])},
                examples=[dict(id='none',quote='直接申请不受理',trace=['apply'],allow=False,status='given')])


class Guard(unittest.TestCase):
    def test_freeform_evidence_cannot_substitute_a_recorded_negative(self):
        m=ticket()
        r=attribute_explore.solve(m,Budget())
        d=start(m,r,Budget())
        for original,meaning in [('票据栏空着','no'),('其他表里写了有票','yes'),('暂无记录','no'),
                                 ('不是无票','no'),('无票。另一页有票','yes')]:
            e=respond(m,r,d,meaning,original,origin='record')
            self.assertEqual((e['status'],e['left']),('review',d['left']))
            self.assertEqual(e['history'][-1]['quote'],original)
        self.assertEqual(respond(m,r,d,'yes','有票！',origin='record')['status'],'same')
        self.assertEqual(respond(m,r,d,'no','无票',origin='record')['status'],'ask')

    def test_missing_or_declined_never_means_no(self):
        m=ticket()
        r=attribute_explore.solve(m,Budget())
        d=start(m,r,Budget())
        for text in ['未知','查无记录','暂无记录，待查','暂不决定','先不回答','没有查到票','还未核实',
                     '不太清楚','不记得了','资料不全','不详','Unknown','N/A','转述有票','暂时不说']:
            next_one=respond(m,r,d,'no',text,origin='user')
            self.assertEqual(next_one['status'],'review',text)
            self.assertEqual(next_one['left'],d['left'])
            self.assertFalse(next_one['shown'])
            self.assertNotIn('已核实',render(m,next_one))
        for text in ['暂不决定','先不回答']:
            held=respond(m,r,d,'defer',text,origin='user')
            self.assertEqual(held['deferred'],['fact:ticket'])
            self.assertEqual(held['left'],d['left'])
        self.assertEqual(respond(m,r,d,'no','无票。',origin='record')['plan']['next'],'policy')

    def test_short_quote_cannot_remove_an_unknown_qualifier(self):
        self.assertTrue(tentative_quote('该单是否办妥待核实。','办妥'))
        self.assertTrue(tentative_quote('这只是转述已付款。','已付款'))
        self.assertFalse(tentative_quote('上次已付款。这次未知。','上次已付款'))

    def test_no_policy_question_before_applicable_fact(self):
        m=ticket()
        report=attribute_explore.solve(m,Budget())
        d=start(m,report,Budget())
        with self.assertRaisesRegex(ValueError,'先核实事实'):
            scene(m,report,d['work'],d['left'],'policy',Budget())

    def test_equivalent_parked_reply_unavailable_even_by_direct_name(self):
        m=equality()
        r=attribute_explore.solve(m,Budget())
        a,b='record:old:a','record:old:b'
        d=start(m,r,Budget(),terms=dict(deferred=[a],consult=[b]))
        with self.assertRaisesRegex(ValueError,'代定暂缓项'):
            scene(m,r,d['work'],d['left'],b,Budget())

    def test_invisible_room_names(self):
        m=two_rooms('进入申请页','进 入申请页。')
        r=learn_rules.solve(m,Budget())
        with self.assertRaisesRegex(ValueError,'看得出区别'):
            start(m,r,Budget())

    def test_distinct_rooms_and_reword_collision(self):
        m=two_rooms('走东门','走西门')
        r=learn_rules.solve(m,Budget())
        d=start(m,r,Budget(),mode='greedy')
        self.assertEqual(d['status'],'ask')
        e=respond(m,r,d,'defer','这一次先不回答',origin='user')
        self.assertEqual(e['status'],'ask')
        self.assertEqual(d['left'],e['left'])
        self.assertNotEqual(render(m,d),render(m,e))
        current=e['shown']['prompt']
        previous=d['shown']['prompt']
        revised=dict(previous=e['seal'],question=answer_card(e)['question'],
                     yes=current['yes'],no=current['no'],why='反例',
                     situation=previous['situation'],ask=previous['ask'])
        with self.assertRaisesRegex(ValueError,'先前问题'):
            reword(e,revised)


if __name__=='__main__':
    unittest.main(verbosity=2)
