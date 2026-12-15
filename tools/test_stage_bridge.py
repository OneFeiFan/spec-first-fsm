"""Independent finite truth tables and scope changes for the handoff bridge."""
from copy import deepcopy
from itertools import combinations,product
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from reply_review import make
from stage_bridge import compile_draft,verify

STAGES=[set(),{'sign'},{'wrap'},{'sign','wrap'}]


def observation(i,kind,done,absent,value):
    extra={} if kind=='exact' else dict(absent=sorted(absent))
    return dict(id='r'+str(i),basis='given',anchor='签字',mode=kind,done=sorted(done),value=value,**extra)


def origin(values=(False,True,False,True)):
    m=dict(source='签字后生效，没签字不生效，封装不影响。',
           steps=dict(sign=dict(name='签字',anchor='签字',after=[]),wrap=dict(name='封装',anchor='封装',after=[])),
           result=dict(ask='是否生效',anchor='生效'),
           evidence=[observation(1,'exact',{'sign'},set(),True),observation(2,'exact',{'wrap'},set(),False)])
    return dict(model=m,review=None,points=[dict(done=sorted(s),value=v) for s,v in zip(STAGES,values)],
                kind='demo',format='stages-1',archive='c'*64,name='合成手续',version='1',effect='生效')


def satisfies(e,values):
    selected=[]
    for i,s in enumerate(STAGES):
        if e['mode']=='exact':
            if s!=set(e['done']):
                continue
        elif not set(e['done'])<=s or set(e['absent'])&s:
            continue
        selected.append(values[i]==e['value'])
    return (any if e['mode']=='some' else all)(selected)


class Bridge(unittest.TestCase):
    def test_full_truth_tables_for_incomplete_examples(self):
        policies=[v for v in product((False,True),repeat=4)
                  if all(not v[i] or v[j] for i,a in enumerate(STAGES)
                         for j,c in enumerate(STAGES) if a<=c)]
        self.assertEqual(len(policies),6)
        # Neither all-true nor all-false may cross this handoff boundary.
        candidates=[v for v in policies if not v[0] and v[-1]]
        pool=[]
        for done,absent,mode,value in product(STAGES,STAGES,['exact','all','some'],[False,True]):
            if done&absent or mode=='exact' and absent:
                continue
            pool.append(observation(len(pool),mode,done,absent,value))
        matched=0
        for pair in combinations(pool,2):
            good=[p for p in policies if all(satisfies(e,p) for e in pair)]
            for v in candidates:
                if v not in good:
                    continue
                req=origin(v)
                req['model']['evidence']=list(pair)
                if len(good)!=1:
                    with self.assertRaisesRegex(ValueError,'另有'):
                        compile_draft(req)
                    continue
                matched+=1
                b=compile_draft(req)
                for key,item in b['events'].items():
                    for code,choice in item['outcomes'].items():
                        for k in choice['at']:
                            i=int(k[1:])
                            self.assertEqual(code=='deny',key in STAGES[i])
                            if code!='deny':
                                target=STAGES.index(STAGES[i]|{key})
                                self.assertEqual(choice['to'],'I'+str(target))
                                self.assertEqual(choice['emit'],['activate'] if v[i]!=v[target] else [])
        self.assertGreater(matched,0)

    def test_certificate_requires_a_whole_order_and_trace(self):
        for action in ('missing','cycle','unreachable','nonmonotone','false-value','assumed','defer','early','never'):
            req=origin()
            if action=='missing':
                del req['points'][1]
            elif action=='cycle':
                req['model']['steps']['sign']['after']=['sign']
            elif action=='unreachable':
                req['model']['steps']['wrap']['after']=['sign']
            elif action=='nonmonotone':
                req['points'][-1]['value']=False
            elif action=='false-value':
                req['model']['evidence'][0]['value']=False
            elif action in ('assumed','defer'):
                req['model']['evidence'][1]['basis']=action
                if action=='defer':
                    del req['model']['evidence'][1]['value']
            else:
                for p in req['points']:
                    p['value']=action=='early'
            with self.subTest(action=action),self.assertRaises(ValueError):
                compile_draft(req)

    def test_not_an_approval_or_a_new_rule(self):
        b=compile_draft(origin())
        with self.assertRaisesRegex(ValueError,'不能互换'):
            verify(b,'project')
        c=deepcopy(b)
        c['events']['sign']['outcomes']['to_I1']['emit']=[]
        with self.assertRaisesRegex(ValueError,'不一致'):
            verify(c)
        c=deepcopy(b)
        c['derivation']['support'][0]['observations']=[]
        with self.assertRaisesRegex(ValueError,'不一致'):
            verify(c)
        with self.assertRaisesRegex(ValueError,'不符'):
            verify(b,'demo',dict(answers=dict(once={}),result=dict(fixed={'I0.sign':'deny'})))

    def test_project_needs_attested_scope_and_exact_wording(self):
        req=origin()
        req['kind']='project'
        with self.assertRaisesRegex(ValueError,'原话审查'):
            compile_draft(req)
        text=req['model']['source']
        statement=dict(id='s',turn='opening',quote=text,kind='stated',statement=text,topic='signed')
        review=make(dict(id='synthetic',opening=text,turns=[]),dict(claims=[statement],questions=[]))
        req['review']=review
        req['model']['record']=dict(seal=review['seal'],topic='handover',
                                     anchors={key:'s' for key in ('封装','签字','生效')})
        b=compile_draft(req)
        self.assertTrue(all(row['source']=='hypothesis' for row in b['rules']+b['obligations']))
        with self.assertRaisesRegex(ValueError,'审查和行为映射'):
            verify(b,'project',{})
        req['effect']='退货'
        with self.assertRaisesRegex(ValueError,'原文'):
            compile_draft(req)


if __name__=='__main__':
    unittest.main(verbosity=2)
