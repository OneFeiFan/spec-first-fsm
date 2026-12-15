"""Only small truth tables. No enumeration of large policy spaces."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
import support_oracle
from permission_support import blocks,distribution,strategy
from permissions import infer,one
from premises import Budget


class Counting(unittest.TestCase):
    def test_single_and_joint_functions_against_enumeration(self):
        count=0
        for n,k in ((2,1),(1,2),(0,2)):
            for rows in product(range(1,1<<(1<<k)),repeat=1<<n):
                b=Budget()
                tables=blocks(n,rows,b)
                self.assertEqual(distribution(n,tables,b),support_oracle.counts(n,k,rows))
                for j in range(k):
                    flag=sum(1<<i for i in range(1<<k) if (1<<j)&i)
                    for r in range(len(rows)):
                        self.assertEqual(distribution(n,tables,b,condition=(r,flag)),
                                         support_oracle.split(n,k,rows,r,j))
                count+=1
        self.assertEqual(count,321)

    def test_inconsistent_rows_and_manual_material_are_not_dropped(self):
        for text in ['只要是会员就能办卡。只有有预约才能办卡。','只要是会员就能办卡。之后看情况。']:
            r=infer(text,Budget(),support=True)
            self.assertIn(r['status'],['excluded','partial','contradiction'])
            self.assertEqual(r['support']['status'],'withheld')
            self.assertNotIn('policies',r['support'])

    def test_impossible_joint_action_masks(self):
        r=infer('只要能登记就不能登记。如果不能登记就能登记。',Budget(),support=True)
        self.assertEqual(r['status'],'contradiction')
        self.assertEqual(r['support']['status'],'withheld')

    def test_action_cycles_require_joint_answers(self):
        r=infer('只有能取餐才能领号。只有能领号才能取餐。',Budget(),support=True)
        s=r['support']
        self.assertEqual(s['dependencies'][0]['fields'],[])
        self.assertEqual((s['policies'],s['worst_questions']),(2,1))
        self.assertEqual(len(s['probe']['coupled']),1)
        self.assertIn(s['probe']['action'],one(r))

    def test_minimality_is_not_the_policy(self):
        r=infer('只要有印章就能开票。',Budget(),support=True)
        s=r['support']
        self.assertEqual((s['policies'],s['minimal_policies'],s['others']),(2,1,1))
        self.assertEqual(s['dependencies'][0]['fields'],[])
        self.assertEqual(s['dependencies'][1]['fields'],['有印章'])
        self.assertFalse(r['approved'] or r['adopted'])

    def test_no_reason_to_ask_is_not_acceptance(self):
        r=infer('只要有印章就能开票。如果没有印章就不能开票。',Budget(),support=True)
        self.assertEqual(r['status'],'same_here')
        self.assertEqual(r['support']['worst_questions'],0)
        self.assertIsNone(r['support']['probe'])

    def test_joint_minimax_from_distinguishable_subsets(self):
        # Independent feasibility by depth. A depth-h query can unite two
        # feasible children if the selected column separates them.
        depth={1<<i:0 for i in range(8)}
        options=[tuple(i for i in range(8) if val>>i&1) for val in range(256)]
        for h in range(1,4):
            prior=list(depth)
            for a in prior:
                for c in prior:
                    if a&c:
                        continue
                    if any(len({x>>j&1 for x in options[a]})==len({x>>j&1 for x in options[c]})==1
                           and (options[a][0]^options[c][0])>>j&1 for j in range(3)):
                        depth.setdefault(a|c,h)
        cost=strategy((170,204,240),Budget())
        self.assertEqual({v:cost(v)[0] for v in range(1,256)},depth)


if __name__=='__main__':
    unittest.main(verbosity=2)
