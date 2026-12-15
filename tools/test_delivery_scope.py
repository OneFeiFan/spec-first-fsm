"""Synthetic revisions and joint-pause proofs. Never approve any project."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'spec-first-fsm/scripts')]
from test_stage_bridge import origin
from stage_bridge import compile_draft,verify as verify_brief
from reply_review import make,prefix
from reply_binding import answers,ready
from spec_only import digest
try:
    import z3
except ImportError:
    z3=None


def revisions():
    def claim(key,kind,quote,turn='opening',topic=None,**extra):
        return dict(id=key,kind=kind,quote=quote,turn=turn,topic=topic or key,statement=quote,**extra)
    core=origin()['model']['source']+'允许办完两项，本单最多生效一次。'
    rows=[claim('law','stated',core),claim('limit','scope','只推这一单。'),claim('skip','outside','不考虑取消。')]
    raw=dict(id='exercise',opening=''.join(r['quote'] for r in rows),turns=[
        dict(id='b',question='先核对同一单吗？',reply='同一单的范围先不定。'),
        dict(id='c',question='恢复讨论吗？',reply='我撤销暂缓。'),
        dict(id='d',question='范围有变化吗？',reply='只看首次办理的这一单。')])
    extra=[claim('pause','defer',raw['turns'][0]['reply'],'b','confirm'),
           claim('resume','withdraw',raw['turns'][1]['reply'],'c','confirm',replaces=['pause']),
           claim('limit2','scope',raw['turns'][2]['reply'],'d','limit',replaces=['limit'])]
    chain=[]
    for i in range(4):
        chain.append(make(prefix(raw,i),dict(claims=rows+extra[:i],questions=[]),chain[-1] if chain else None))
    return chain


def request(r,i):
    req=origin()
    req.update(kind='project',review=r,version=str(i))
    req['model'].update(source='\n'.join([r['data']['opening'],*(t['reply'] for t in r['data']['turns'])]),
        record=dict(seal=r['seal'],topic='handover',anchors=dict.fromkeys(('签字','封装','生效'),'law')))
    return req


class Boundaries(unittest.TestCase):
    def test_only_current_scope_and_no_authority(self):
        a,b,c,d=revisions()
        with self.assertRaisesRegex(ValueError,'未决'):
            compile_draft(request(b,2))
        brief=compile_draft(request(d,4))
        self.assertNotIn('只推这一单',brief['inside'])
        self.assertIn('只看首次办理的这一单。',brief['inside'])
        self.assertIn('不考虑取消。',brief['outside'])
        self.assertIn('跨单',brief['outside'])
        self.assertTrue(all(row['source']=='hypothesis' for row in brief['rules']))
        altered=deepcopy(brief)
        altered['outside']='无'
        with self.assertRaisesRegex(ValueError,'不一致'):
            verify_brief(altered)
        req=request(d,4)
        req['effect']=req['model']['result']['anchor']='只看首次办理'
        del req['model']['record']['anchors']['生效']
        req['model']['record']['anchors'][req['effect']]='limit2'
        with self.assertRaisesRegex(ValueError,'明确陈述|范围'):
            compile_draft(req)

    @unittest.skipUnless(z3,'需要 Z3')
    def test_preapproval_via_two_intermediate_records(self):
        from discover import main,verify
        chain=revisions()
        with TemporaryDirectory() as folder:
            root=Path(folder)
            def save(name,item):
                p=root/name
                p.write_text(json.dumps(item),'utf8')
                return p
            reviews=[save('raw'+str(i),r) for i,r in enumerate(chain)]
            def run(i,scope,*options):
                review=chain[i]
                brief=compile_draft(request(review,i))
                table={r['at']+'.'+r['on']:r['result'] for r in brief['rules']}
                targets={key:dict(source='material',rows={},goals=[]) for key in (scope,'skip')}
                targets['law']=dict(source='material',rows=table,goals=['once.activate','reach.I3'])
                links=dict(brief=digest(brief),review=review['seal'],map=targets)
                p=root/str(i)
                argv=['discover.py',save('brief'+str(i),brief),'--out',p,'--replies',reviews[i],
                      '--bindings',save('links'+str(i),links),*options]
                with redirect_stdout(StringIO()),patch.object(sys,'argv',list(map(str,argv))):
                    self.assertEqual(main(),0)
                result=verify(p)
                self.assertEqual(result['result']['status'],'review')
                self.assertEqual(result['history'],[])
                self.assertFalse(result['reply_check']['issues'])
                self.assertEqual(ready(result,brief,brief['obligations']),result['reply_check'])
                return result
            original=run(0,'limit')
            final=run(3,'limit2','--revision-of',root/'0','--via-review',reviews[1],'--via-review',reviews[2])
            self.assertEqual(final['revision']['previous'],original['seal'])
            self.assertEqual(final['reply_bundle']['review_chain']['via'],chain[1:3])
            self.assertEqual(set(final['reply_check']['bound']),{'limit2','skip','law'})


@unittest.skipUnless(z3,'需要 Z3')
class Joint(unittest.TestCase):
    def test_unprotected_older_record_cannot_accept_a_pick_first(self):
        from argparse import Namespace
        from discover import update
        history=[dict(id='open.desk',op='deferred',quote='先不定。')]
        q=dict(status='ask',questions=[dict(id='open.'+k,options=['yes','deny']) for k in ('desk','send')],
               deferred=['open.desk'])
        legacy=dict(history=history,answers=answers(history),result=q)
        args=Namespace(quote='不允许寄送。',choose='open.send=deny',undo=None,approve=None,once=None)
        with self.assertRaisesRegex(ValueError,'联合检查'):
            update(legacy,args)

    def test_native_defer_projection_is_independently_replayable(self):
        from discover import main,verify
        from check_discovery import inspect,verify_pauses
        b=dict(name='领取',version='甲',inside='一次领取',outside='补领',initial='open',
            states=dict(open='未领',done='已领'),effects={},sources=dict(c=dict(kind='contract',text='必须可以领取。')),
            events={name:dict(action=name,question='允许办理吗？',outcomes=dict(
                yes=dict(text='受理',to='open' if name=='query' else 'done',at=['open']),
                deny=dict(text='拒绝',to='='))) for name in ('desk','mail','query')},
            rules=[],obligations=[dict(kind='reach',value='done',source='c')])
        with TemporaryDirectory() as folder:
            d=Path(folder)
            src=d/'input.json'
            src.write_text(json.dumps(b),'utf8')
            def go(label,*cmd):
                with patch.object(sys,'argv',list(map(str,['discover',*cmd,'--out',d/label]))),redirect_stdout(StringIO()):
                    self.assertEqual(main(),0)
                return verify(d/label)
            go('start',src)
            record=go('pause','--prev',d/'start','--defer','open.desk','--quote','暂缓。')
            self.assertIn('open.mail',record['result']['protected']['blocked'])
            self.assertEqual(inspect(d/'pause')['distinct_behaviors'],6)
            worlds={i:({'open.desk':x,'open.mail':y,'open.query':z},None) for i,(x,y,z) in
                enumerate((x,y,z) for x,y in [('yes','yes'),('yes','deny'),('deny','yes')] for z in ('yes','deny'))}
            corrupted=deepcopy(record)
            corrupted['result']['protected']['blocked']['open.mail']['lost']['open.desk']='yes'
            with self.assertRaisesRegex(ValueError,'重现'):
                verify_pauses(corrupted,worlds)
            corrupted['result']['protected']['blocked'].clear()
            with self.assertRaisesRegex(ValueError,'遗漏'):
                verify_pauses(corrupted,worlds)
            go('allowed','--prev',d/'pause','--choose','open.query=yes','--quote','允许查询。')
            self.assertTrue(inspect(d/'allowed')['checked'])

    def test_losing_a_pair_even_when_each_answer_is_still_available(self):
        from proof_base import Budget,Unproved
        from synthesis import Space
        from discover import available,protect,update
        from argparse import Namespace
        b=dict(name='档案',version='1',inside='单次',outside='重开',initial='open',
            states=dict(open='未交',done='已交'),effects={},sources=dict(c=dict(kind='contract',text='至少一种方式可交付。')),
            events={name:dict(action=name,question='允许办理吗？',outcomes=dict(
                yes=dict(text='交付',to='done',at=['open']),deny=dict(text='拒绝',to='=')))
                for name in ('desk','mail','courier')},
            rules=[],obligations=[dict(kind='reach',value='done',source='c')])
        held={'open.desk','open.mail'}
        hist=[dict(id=k,op='deferred',quote='先不定。') for k in sorted(held)]
        a=answers(hist)
        t=Budget(3000)
        sp=Space(b,a,t)
        r=sp.solve()
        with self.assertRaisesRegex(Unproved,'联合取值'):
            sp.screen_pauses(held,r['questions'],limit=3)
        protect(b,a,r,None,sp,t)
        guard=r['protected']
        self.assertEqual(guard['count'],4)
        self.assertEqual(guard['blocked'],{'open.courier':dict(answer='deny',lost=dict.fromkeys(held,'deny'))})
        self.assertFalse(available(r))
        with self.assertRaisesRegex(ValueError,'保留'):
            update(dict(history=hist,result=r),Namespace(quote='只允许一次',approve=None,once='something',choose=None))
        # Exhausting the projection budget cannot make an unsafe question eligible.
        with patch.object(sp,'screen_pauses',side_effect=Unproved('预算不足')):
            protect(b,a,r,None,sp,t)
        self.assertEqual(r['protected']['unknown'],'预算不足')
        self.assertFalse(available(r))


if __name__=='__main__':
    unittest.main(verbosity=2)
