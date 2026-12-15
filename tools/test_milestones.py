"""Use independent truth tables to check stage inference and quantified histories."""
from itertools import product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from milestones import solve, page
from premises import Budget, Limit
from reply_review import make
from upsets import Family

# A and B can happen in either order. Terminal value cannot revert once true.
TABLE = [bits for bits in product([False,True], repeat=4)
         if bits[0]<=bits[1]<=bits[3] and bits[0]<=bits[2]<=bits[3]]
PLACES = [frozenset(s) for s in ('','a','b','ab')]


def model(*rows):
    return dict(source='双方要签收。甲方签收，乙方签收。甲签算收到，没签不算收到。签收先不定。',
                steps={k:dict(name=v,anchor=v,after=[]) for k,v in zip('ab',['甲方签收','乙方签收'])},
                result=dict(ask='对方已经收到吗', anchor='签收'),
                evidence=[dict(row,id=str(i)) for i,row in enumerate(rows)])


def case(steps, value, mode='exact', **kw):
    out = dict(done=list(steps), value=value, mode=mode, basis='given', anchor='甲签算收到' if value else '没签不算收到')
    return {**out,**kw}


def held(steps):
    return dict(done=list(steps),mode='exact',basis='defer',anchor='签收先不定')


def answer(m):
    return solve(m,Budget())


class Milestones(unittest.TestCase):
    def test_all_diamond_boundaries(self):
        for samples in product([None,False,True], repeat=4):
            m = model(*(case(sorted(PLACES[i]),x, basis='assumed') for i,x in enumerate(samples) if x is not None))
            truth = [v for v in TABLE if all(x is None or x==v[i] for i,x in enumerate(samples))]
            r = answer(m)
            if not truth:
                self.assertEqual(r['status'],'conflict')
                self.assertTrue(r['needs_assumption'])
                continue
            self.assertEqual(r['policy_count'],len(truth))
            places = [frozenset(s['done']) for s in r['stages']]
            self.assertEqual(places,PLACES)
            if len(truth)==1:
                self.assertEqual(r['status'],'same')
                self.assertEqual([i in r['unique']['values'] for i in range(4)],list(truth[0]))
            else:
                i = r['focus']
                def yes(j):
                    return sum(v[j] for v in truth)
                self.assertEqual(r['split'],dict(yes=yes(i),no=len(truth)-yes(i)))
                self.assertEqual(max(r['split'].values()),min(max(yes(j),len(truth)-yes(j)) for j in range(4)))
                witnesses = [tuple(k in x['values'] for k in range(4)) for x in r['example'].values()]
                self.assertTrue(all(w in truth for w in witnesses))
                self.assertEqual([j for j in range(4) if witnesses[0][j]!=witnesses[1][j]], [i])

    def test_quantifiers_over_missing_steps(self):
        for (a,b),mode,value in product(product([-1,0,1],repeat=2),('some','all'),(False,True)):
            done = {k for k,v in zip('ab',[a,b]) if v==1}
            absent = {k for k,v in zip('ab',[a,b]) if v==-1}
            ids = [i for i,p in enumerate(PLACES) if done<=p and not absent&p]
            quant = all if mode=='all' else any
            expected = sum(quant(bits[i]==value for i in ids) for bits in TABLE)
            r = answer(model(case(sorted(done),value,mode,absent=sorted(absent),basis='assumed')))
            self.assertEqual(r['policy_count'],expected)
            self.assertEqual(r['constraints'][0]['possible'],len(ids))

    def test_joint_hold_projection(self):
        for subset in range(1,16):
            lock = [i for i in range(4) if (1<<i)&subset]
            r = answer(model(*(held(sorted(PLACES[i])) for i in lock)))
            full = {tuple(bits[i] for i in lock) for bits in TABLE}
            for j,stage in enumerate(r['stages']):
                legal = all({tuple(bits[i] for i in lock) for bits in TABLE if bits[j]==answer} == full
                            for answer in (True,False))
                self.assertEqual(stage['protected'],not legal)
            self.assertEqual(r['status']=='held',all(s['protected'] for s in r['stages']))
            if r['status']!='held':
                self.assertFalse(r['stages'][r['focus']]['protected'])

    def test_hold_already_inferred(self):
        r = answer(model(held('a'),case('',True,basis='assumed')))
        self.assertEqual(r['held_forced'],[dict(id='0',by_given=False)])
        self.assertEqual(r['status'],'review')
        self.assertNotIn('unique',r)
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_single_question(self):
        m = model()
        m['result']['ask']='到了吗？要通知吗？'
        with self.assertRaises(ValueError):
            answer(m)
        m = model()
        m['steps']['a']['name']='甲方签收\n要代签吗'
        with self.assertRaises(ValueError):
            answer(m)

    def test_given_requires_stated_and_bound_turn(self):
        m = model(case('a',True))
        m['result']['anchor'] = '双方要签收'
        opening = '双方要签收。甲方签收，乙方签收。甲签算收到吗？'
        text = '甲签算收到。'
        m['source'] = opening+'\n'+text
        data = dict(id='sample',opening=opening,turns=[dict(id='turn',question='规则有定论吗？',reply=text)])
        a = dict(id='a',topic='intro',turn='opening',quote=opening,kind='context',statement='来源')
        for kind in ['reported','context','proposal','uncertain','stated']:
            b = dict(id='b',topic='single',turn='turn',quote=text,kind=kind,statement=text)
            r = make(data,dict(claims=[a,b],questions=[]))
            m['record']=dict(seal=r['seal'],topic='other',anchors={'甲方签收':'a','乙方签收':'a','双方要签收':'a','甲签算收到':'b'})
            if kind=='stated':
                self.assertTrue(solve(m,Budget(),review=r)['stages'][1]['value'])
            else:
                with self.assertRaisesRegex(ValueError,'明确陈述'):
                    solve(m,Budget(),review=r)

    def test_distinct_hold_from_review(self):
        m = model(held('a'))
        a = dict(id='a',topic='intro',turn='opening',quote='双方要签收。甲方签收，乙方签收。',kind='context',statement='说明')
        h = dict(id='h',topic='first',turn='opening',quote='签收先不定',kind='defer',statement='甲签的场景暂缓')
        rec = make(dict(id='e',opening=m['source'],turns=[]),dict(claims=[a,h],questions=[]))
        m['record']=dict(seal=rec['seal'],topic='timing',
                         anchors={'甲方签收':'a','乙方签收':'a','签收':'a','签收先不定':'h'})
        ans = solve(m,Budget(),review=rec)
        self.assertEqual(ans['stages'][ans['focus']]['done'],['b'])
        m['record']['topic']='first'
        self.assertEqual(solve(m,Budget(),review=rec)['status'],'withheld')

    def test_conflict_and_assumption(self):
        r = answer(model(case('',True),case('a',False)))
        self.assertEqual(r['status'],'conflict')
        self.assertFalse(r['needs_assumption'])
        self.assertEqual(r['conflict']['stages'],[0,1])
        r = answer(model(case('a',True), case('ab',False,basis='assumed')))
        self.assertTrue(r['needs_assumption'])

    def test_missing_precondition_and_cycle(self):
        m = model(case('b',True))
        m['steps']['b']['after'] = ['a']
        self.assertEqual(answer(m)['status'],'unreachable')
        m['evidence'][0].update(mode='some',absent=[])
        self.assertEqual(answer(m)['constraints'][0]['low'],2)
        m['steps']['a']['after'] = ['b']
        with self.assertRaisesRegex(ValueError,'循环'):
            answer(m)

    def test_tentative_or_unrelated_pause(self):
        with self.assertRaises(ValueError):
            answer(model(dict(held('a'),anchor='甲方签收')))
        with self.assertRaises(ValueError):
            answer(model(case('a',True,anchor='签收先不定')))
        with self.assertRaises(ValueError):
            answer(model(case('a',True,'all')))

    def test_count_timeout_does_not_erase_verified_pair(self):
        m = model()
        with patch.object(Family,'best',side_effect=Limit('simulated')):
            r = answer(m)
        self.assertFalse(r['optimal_one_step'])
        self.assertNotIn('split',r)
        self.assertIn('未算完',page(m,r))
        self.assertIn('example',r)
        with self.assertRaises(Limit):
            solve(m,Budget(),limit=2)


if __name__=='__main__':
    unittest.main(verbosity=2)
