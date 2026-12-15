"""The first decision stays fixed, while the rest should cover distinct ordinary actions."""
import itertools
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from ordinary_review import choose


def best(links,limit,pin):
    # Each question can carry one ordinary outcome, or no independent one.
    choices=list(links)
    n=len(links)
    result=0
    for selected in itertools.combinations(choices[pin:],min(n,limit)-pin):
        active=choices[:pin]+list(selected)
        for xs in itertools.product(*[[None,*links[k]] for k in active]):
            result=max(result,len(set(xs)-{None}))
    return result


class Selection(unittest.TestCase):
    def test_all_three_by_three(self):
        units=['input','order','handout']
        for mask in range(1<<9):
            links={q:[u for i,u in enumerate(units) if mask & (1<<(i+3*j))]
                   for j,q in enumerate(['a','b','c'])}
            expected=best(links,3,1)
            for limit,pin in [(1,1),(2,1),(3,2)]:
                r=choose(units,links,limit,pin)
                self.assertEqual(r['maximum'],best(links,limit,pin))
                self.assertEqual(r['total'],expected)
                self.assertEqual(r['agenda'][:pin],list(links)[:pin])
                s=r['shortfall']
                neighbors={q for q,marks in links.items() if set(marks)&set(s['outcomes'])}
                self.assertEqual(neighbors,set(s['questions']))
                self.assertEqual(len(s['outcomes'])-len(neighbors),3-expected)

    def test_separate_missing_from_capacity(self):
        links=dict(first=[],one=['x'],two=['x'],three=['y','z'],four=['y'])
        r=choose(['x','y','z','w'],links,3,1)
        self.assertEqual(r['agenda'],['first','one','three'])
        self.assertEqual(r['reserve'],['two','four'])
        self.assertEqual((r['original'],r['maximum'],r['total']), (1,2,3))
        self.assertEqual(r['unaddressed'],['w'])
        self.assertEqual(r['shortfall']['missing'],1)
        r=choose(['x','y','z','w'],links,6,1)
        self.assertEqual(r['assignment']['z'],'three')
        self.assertEqual(r['assignment']['y'],'four')


def sample():
    from inquiry import scan
    r=scan('先选择心仪的班次。排好班次再提前提醒。换人的事先不定。','exercise')
    t=dict(sources=['S1','S2'],angle='选择',change='假如面对两个合适的班次。',
           question='能选两个意向吗？',options=['只保留首选','也接受一个备选'],impact='输入能否提交')
    second=dict(t,question='正常情况下提前多久？')
    cards=dict(text_hash=r['text_hash'],known={},conflicts=[],decisions=dict(first=t,notice=second),
               ordinary=dict(limit=2,links=dict(first=['pick'],notice=['lead']),outcomes={
                   'pick':dict(clause='S1',quote='选择心仪的班次',deliver='他能填几个'),
                   'lead':dict(clause='S2',quote='提前提醒',deliver='提醒时间'),
                   'update':dict(clause='S3',quote='换人',deliver='换谁',status='deferred',
                                 basis=dict(clause='S3',quote='先不定'))}))
    return r,cards


class Source(unittest.TestCase):
    def test_cue_matching_and_scope(self):
        from inquiry import review
        r,c=sample()
        a=review(r,c)['ordinary']
        self.assertEqual(a['maximum'],2)
        self.assertEqual(a['resolved'],{'update':'deferred'})
        self.assertEqual(a['displays'],1)
        self.assertTrue(any(x['id'] in a['unmapped_cues'] and x['clause']=='S2' for x in r['ordinary_cues']))
        c['ordinary']['links']['notice'].append('update')
        with self.assertRaisesRegex(ValueError,'暂缓'):
            review(r,c)

    def test_empty_candidate_and_bad_link(self):
        from inquiry import review
        r,c=sample()
        c['decisions']['first']['sources']=['S2']
        with self.assertRaisesRegex(ValueError,'原句'):
            review(r,c)
        c['decisions'].clear()
        c['ordinary']['links'].clear()
        a=review(r,c)['ordinary']
        self.assertEqual((a['displays'],a['shortfall']['missing']),(0,2))

    def test_gaps_are_not_business_approval(self):
        from inquiry import review
        r,c=sample()
        c['ordinary']['outcomes']['order']=dict(clause='S2',quote='排好',deliver='正常顺序')
        c['ordinary']['links']['notice'].append('order')
        res=review(r,c)
        self.assertFalse(res['adopted'] or res['frozen'])
        self.assertEqual(res['ordinary']['unaddressed'],[])
        self.assertEqual(res['ordinary']['shortfall'],dict(outcomes=['lead','order'],questions=['notice'],missing=1))


if __name__=='__main__':
    unittest.main(verbosity=2)
