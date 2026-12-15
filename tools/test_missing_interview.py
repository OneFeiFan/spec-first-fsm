"""Only an explicitly permitted failed lookup may use an information-free branch."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]/'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from attribute_explore import solve
from contrast import read
from interview import answer_card,continue_with,render,start
from premises import Budget


class Lookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=read(ROOT/'assets/induction/copies.json')
        cls.terms=read(ROOT/'assets/induction/copies-terms.json')
        cls.r=solve(cls.m,Budget())

    def answer(self,d,text,meaning='unknown',origin='record'):
        a=dict(answer_card(d),quote=text,origin=origin,meaning=meaning,why='字段、时间和入口已核对。')
        return continue_with(self.m,self.r,d,a,Budget())

    def test_reliability_changes_the_bound(self):
        a=start(self.m,self.r,Budget(),terms=self.terms,max_cost=2)
        self.assertEqual((a['status'],a['plan']['minimum_required']),('unknown',3))
        ordinary={k:v for k,v in self.terms.items() if k!='lookups'}
        d=start(self.m,self.r,Budget(),terms=ordinary,max_cost=2)
        self.assertEqual(d['plan']['worst_cost'],1)
        self.assertEqual(self.answer(d,'未查到')['status'],'review')
        both=deepcopy(self.terms)
        both['lookups']['failures']=2
        self.assertEqual(start(self.m,self.r,Budget(),terms=both)['status'],'blocked')

    def test_lost_paper_and_a_real_negative(self):
        d=start(self.m,self.r,Budget(),terms=self.terms)
        e=self.answer(d,'未查到。')
        self.assertEqual(e['left'],d['left'])
        self.assertEqual(e['plan']['missed'],['fact:paper'])
        self.assertEqual((e['plan']['next'],e['spent'],e['plan']['worst_cost']),('fact:screen',1,2))
        f=self.answer(e,'电子名单没有小周','no')
        self.assertEqual((f['result'],f['spent'],len(f['left'])),('no',3,1))
        self.assertIn('仍未查到',render(self.m,f))
        self.assertNotIn('纸名单没有小周',render(self.m,f))
        self.assertFalse(f['adopted'] or f['frozen'])

    def test_withdrawal_pause_and_further_loss_are_not_permissions(self):
        d=start(self.m,self.r,Budget(),terms=self.terms)
        for text,value,origin in [('查无记录','no','record'),('据说没查到','unknown','reported'),
                                 ('查不到的话就通融','unknown','user'),('我不知道','unknown','user')]:
            result=self.answer(d,text,value,origin)
            self.assertEqual((result['status'],result['left']),('review',d['left']))
        e=self.answer(d,'没查到')
        missed=self.answer(e,'也没有查到')
        self.assertEqual(missed['status'],'review')
        again=self.answer(e,'查无记录')
        self.assertEqual(again['status'],'review')
        self.assertEqual(again['left'],e['left'])
        self.assertIsNone(again['shown'])
        blocked=self.answer(e,'暂时不回答','defer','user')
        self.assertEqual(blocked['status'],'blocked')
        self.assertEqual(blocked['deferred'],['fact:screen'])
        self.assertEqual(blocked['plan']['missed'],['fact:paper'])
        pause=self.answer(d,'暂不决定','defer','user')
        self.assertEqual(pause['status'],'blocked')
        self.assertIn('fact:screen',pause['plan']['protected'])

    def test_only_approved_lookup_fields(self):
        with self.assertRaises(ValueError):
            start(self.m,self.r,Budget(),terms=self.terms,mode='greedy')
        for changes in [dict(fallible=['policy']),dict(basis=''),dict(failures=True),dict(failures=3)]:
            terms=deepcopy(self.terms)
            terms['lookups'].update(changes)
            with self.assertRaises(ValueError):
                start(self.m,self.r,Budget(),terms=terms)


if __name__=='__main__':
    unittest.main(verbosity=2)
