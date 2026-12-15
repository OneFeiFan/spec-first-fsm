"""Tiny independent oracle for join learning, scope-equivalence and missing relations."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from contrast import read
from join_rules import solve, page
from premises import Budget, Limit
from reply_review import make


def sample():
    return {'source':'书分馆藏，馆长收书。借阅计入。', 'types':{'p':'人','g':'馆','s':'书'},
            'links':{'a':{'from':'p','to':'g','anchor':'馆长','name':'管理的馆'},
                     'b':{'from':'g','to':'s','anchor':'馆藏','name':'馆藏图书'}},
            'task':{'from':'p','to':'s','anchor':'借阅','ask':'可以借出吗'},'records':{}}


def record(labels):
    return dict(anchor='借阅计入',basis='given',counts=dict(p=2,g=1,s=1),
                facts={'a':{'yes':[[0,0],[1,0]]}},labels=labels)


def answer(m,**kw):
    return solve(m,Budget(),**kw)


def first(r):
    return next(iter(r['hypotheses'].values()))


class Joins(unittest.TestCase):
    def test_shared_group(self):
        # Three training labels known. Use *partial* input with negative edges for two missing pairs.
        m = read(ROOT/'assets/induction/choir-rights.json')
        r = m['records']['lesson']
        for name,absent in [('use',1),('rent',2)]:
            del r['facts'][name]['closed']
            r['facts'][name]['no'] = [[0,absent]]
        ans = answer(m,scope=3)
        self.assertEqual(ans['status'],'ask')
        self.assertEqual(len(ans['classes']),2)
        w = ans['probes'][0]
        self.assertEqual([ans['hypotheses'][w[k][0]]['rule']['op'] for k in ('yes','no')],['both','shared'])
        self.assertEqual(sum(w['world']['counts'].values()),4)
        self.assertEqual(sum(map(len,w['world']['facts'].values())),4)
        self.assertIn('同一乐团',page(m,ans))
        m['links']['member']['out']='lone'
        x = answer(m,scope=3)
        self.assertEqual((x['status'],len(x['candidates']),len(x['classes'])),('same_here',2,1))

    def test_shared_completion_vs_separate(self):
        m = sample()
        m['records']['both'] = record([[0,0,True],[1,0,False]])
        r = answer(m)
        self.assertEqual(r['status'],'no_fit')
        self.assertEqual(first(r)['observations']['both']['core'],[0,1])
        m['records'] = {'first':record([[0,0,True]]),'second':record([[1,0,False]])}
        r = answer(m)
        self.assertEqual(first(r)['status'],'contingent')
        self.assertIn('同一现场',page(m,r))
        hit = first(r)['observations']['first']
        miss = first(r)['observations']['second']
        self.assertEqual(hit['fit']['world']['facts']['b'],[[0,0]])
        self.assertEqual(miss['fit']['world']['facts']['b'],[])
        self.assertIn('某些补全',page(m,r))

    def test_known_false_is_not_missing(self):
        m = sample()
        obs = record([[0,0,True]])
        obs['facts']['b'] = dict(yes=[],no=[[0,0]])
        m['records']['q'] = obs
        self.assertEqual(answer(m)['status'],'no_fit')
        obs['labels'][0][2] = False
        self.assertEqual(first(answer(m))['status'],'robust')

    def test_excluded_assumed_vs_infeasible(self):
        m = sample()
        m['links']['b']['out']='one'
        m['records']={'a':record([[0,0,True]]),'b':dict(record([[1,0,False]]),basis='assumed')}
        r = answer(m)
        self.assertEqual(r['status'],'assumption_conflict')
        self.assertEqual(r['given_only'],r['excluded_by_assumptions'])
        m['records']['b']['facts']['b']={'yes':[],'closed':True}
        r = answer(m)
        self.assertEqual(r['status'],'invalid_assumptions')
        self.assertEqual((r['invalid_assumed'],r['invalid']),(['b'],[]))
        self.assertEqual(len(r['given_only']),1)
        self.assertIn('假设表',page(m,r))
        m['records']['b']['basis']='given'
        self.assertEqual(answer(m)['status'],'inconsistent_facts')

    def test_scope_truth(self):
        # Primitive truth table over two relations, no intermediate objects.
        m = sample()
        m['links']['a']['to']='s'
        m['links']['b']['from']='p'
        r = answer(m,scope=1)
        all_tables = [(a,b,a or b,a and b,a and not b,b and not a) for a,b in product([0,1],repeat=2)]
        self.assertEqual(len(set(zip(*all_tables))),len(r['classes']))
        self.assertEqual(len(r['probes']),len(r['classes'])-1)
        self.assertTrue(r['probes'][0]['all_candidates'])
        self.assertFalse(any(q['all_candidates'] for q in r['probes'][1:]))
        m['laws']=[dict(left=['a'],right=['b'],op='equal',anchor='馆藏')]
        r = answer(m,scope=1)
        self.assertEqual(sorted(len(x['members']) for x in r['classes']),[2,4])
        self.assertIn([False],[x['possible'] for x in r['classes']])

    def test_zero_objects_and_constant(self):
        m = sample()
        del m['links']['b']
        m['links']['a']['to']='s'
        m['links']['a']['out']='one'
        self.assertEqual(answer(m,scope=1)['status'],'constant')
        m['links']['a']['back']='one'
        m['links']['a']['out']='set'
        m['laws']=[dict(left=['a'],right=['a'],op='disjoint',anchor='馆藏')]
        self.assertEqual(answer(m)['status'],'no_pair')

    def test_wrong_count_and_hypothesis_budget(self):
        m = sample()
        m['records']['a'] = record([[0,0,True]])
        with self.assertRaisesRegex(ValueError,'对象数'):
            answer(m,scope=1)
        m['records'] = {}
        m['links']['c'] = {**deepcopy(m['links']['b']),'name':'图书借出'}
        with self.assertRaises(Limit):
            answer(m,maximum=2)
        m['task']['ask']='可以吗？可以代签吗？'
        with self.assertRaises(ValueError):
            answer(m)

    def test_only_stated_can_be_given(self):
        m = sample()
        m['records']['a'] = record([[0,0,True]])
        claim = dict(id='one',topic='claims',kind='reported',turn='opening',quote=m['source'],statement='转述')
        review = make(dict(id='case',opening=m['source'],turns=[]),dict(claims=[claim],questions=[]))
        m['record']=dict(topic='eligible',seal=review['seal'],anchors={q:'one' for q in ['借阅计入','馆长','馆藏','借阅']})
        with self.assertRaisesRegex(ValueError,'明确陈述'):
            answer(m,review=review)

    def test_same_type_pair_may_be_two_people(self):
        # Agreement on the diagonal is insufficient. The first unconstrained edge
        # differs from its inverse only on an ordered pair of distinct people.
        m = sample()
        del m['links']['b']
        m['links']['a']['to'] = m['task']['to'] = 'p'
        r = answer(m,hops=1)
        # The root may distinguish an "except" rule already on the diagonal.
        paths = {k for k,item in r['hypotheses'].items() if item['rule']['op']=='path'}
        self.assertEqual(len(paths),2)
        cut = next(q for q in r['probes'] if paths & set(q['yes']) and paths & set(q['no']))
        self.assertEqual(cut['object'],1)
        self.assertEqual(cut['world']['counts']['p'],2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
