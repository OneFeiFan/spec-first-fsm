"""Exercise non-adjacent reply revisions without a solver or a project approval."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from reply_binding import attach,inspect,lines,ready,validate_material
from reply_review import make,prefix
from spec_only import digest

TOPIC='open.send'
QUESTION='登记后可以寄出吗？'
TABLE={TOPIC:'yes'}
GOALS=[dict(kind='reach',value='sent')]
TEXT='登记后可以寄出。'
BRIEF=dict(sources=dict(raw=dict(kind='user',text=TEXT)),rules=[])
PROOF=dict(source='raw',rows=TABLE,goals=['reach.sent'])


def claim(key,turn,kind,quote,**more):
    return dict(id=key,turn=turn,topic=TOPIC,kind=kind,quote=quote,statement=quote,**more)


def chain():
    turns=[dict(id='t1',question=QUESTION,reply='这件事先不定。'),
           dict(id='t2',question='要解除这件事的暂缓吗？',reply='我撤销暂缓。'),
           dict(id='t3',question=QUESTION,reply=TEXT)]
    raw=dict(id='private-example',opening='登记和寄送。',turns=turns)
    q=dict(topic=TOPIC,refs=['open'],question=QUESTION,change='登记刚完成',
           options=['允许寄出','留在原处'],impact='能否寄出')
    a=[claim('open','opening','context',raw['opening'])]
    first=make(prefix(raw,0),dict(claims=a,questions=[q]))
    b=a+[claim('hold','t1','defer',turns[0]['reply'])]
    paused=make(prefix(raw,1),dict(claims=b,questions=[],
                followup={TOPIC:dict(claims=['hold'],reason='原答明确要求暂停')}),first)
    c=b+[claim('clear','t2','withdraw',turns[1]['reply'],replaces=['hold'])]
    resumed=make(prefix(raw,2),dict(claims=c,questions=[q]),paused)
    d=c+[claim('sent','t3','stated',TEXT)]
    final=make(raw,dict(claims=d,questions=[],
               followup={TOPIC:dict(claims=['sent'],reason='按本次回复办理')}),resumed)
    return first,paused,resumed,final


def links(review):
    return dict(brief=digest(BRIEF),review=review['seal'],
                map=dict(sent=PROOF) if 'sent' in review['active'] else {})


def reseal(record):
    record['seal']=digest({k:v for k,v in record.items() if k!='seal'})


class ReviewChain(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.c,self.d=chain()
        self.start=attach(BRIEF,self.a,links(self.a))

    def connect(self,*via):
        return attach(BRIEF,self.d,links(self.d),older=self.start,via=via)

    def test_round_trip_and_scope(self):
        self.start['notes']=[dict(quote=TEXT)]
        bundle=self.connect(self.b,self.c)
        self.assertEqual(bundle['notes'],self.start['notes'])
        self.assertEqual(bundle['review_chain'],dict(anchor=self.a,via=[self.b,self.c]))
        report=inspect(bundle,BRIEF,TABLE,GOALS)
        self.assertEqual(report['issues'],[])
        self.assertEqual(set(report['bound']),{'sent'})
        record=dict(reply_check=report,reply_bundle=bundle,result=dict(fixed=TABLE))
        self.assertEqual(ready(record,BRIEF,GOALS),report)
        text='\n'.join(lines(bundle,report))
        for review in self.a,self.b,self.c,self.d:
            self.assertIn(review['seal'][:12],text)
        del bundle['review_chain']
        with self.assertRaises(ValueError):
            ready(record,BRIEF,GOALS)

    def test_missing_bundle_cannot_turn_a_chain_into_an_unbound_delivery(self):
        bundle=self.connect(self.b,self.c)
        report=inspect(bundle,BRIEF,TABLE,GOALS)
        with self.assertRaisesRegex(ValueError,'缺少核对'):
            ready(dict(reply_check=report),BRIEF,GOALS)
        self.assertIsNone(ready({},BRIEF,GOALS))

    def test_old_bundles_and_unresolved_endpoint(self):
        again=attach(BRIEF,self.a,links(self.a),older=self.start)
        self.assertEqual(again,self.start)
        brief=attach(BRIEF,self.b,links(self.b),older=again)
        self.assertEqual(set(brief),{'review','links','notes'})
        self.assertNotIn('review_chain',inspect(brief,BRIEF,TABLE,GOALS))
        resumed=attach(BRIEF,self.c,links(self.c),older=again,via=[self.b])
        self.assertIn('仍有未回答的问题',inspect(resumed,BRIEF,TABLE,GOALS)['issues'])
        end=attach(BRIEF,self.d,links(self.d),older=resumed)
        self.assertEqual(end['review_chain'],dict(anchor=self.a,via=[self.b,self.c]))
        self.assertEqual(attach(BRIEF,self.d,links(self.d),older=end),end)

    def test_skip_duplicate_shuffle_or_wrong_anchor(self):
        for via in [(),(self.c,),(self.b,),(self.c,self.b),(self.b,self.b,self.c),
                    (self.a,self.b,self.c),(self.b,self.c,self.d),(None,self.c)]:
            with self.subTest(n=len(via)),self.assertRaises(ValueError):
                self.connect(*via)
        with self.assertRaises(ValueError):
            attach(BRIEF,self.d,links(self.d),via=[self.b,self.c])
        with self.assertRaises(ValueError):
            attach(BRIEF,self.d,links(self.d),older=self.start,via={})

    def test_resealed_individually_valid_records_must_also_match_each_other(self):
        for change in ('omit','rename','rephrase','prepend','mutate'):
            trial=self.connect(deepcopy(self.b),deepcopy(self.c))
            b,c=trial['review_chain']['via']
            if change=='omit':
                b['question_history'].clear()
            elif change=='rename':
                b['claims'][0]['statement']='另一条解释'
            elif change=='rephrase':
                b['question_history'][0]['question']['change']='起点改变'
            elif change=='prepend':
                b['data']['id']='other-example'
            else:
                b['question_history'][0]['move']['claims']=['open']
            reseal(b)
            validate_material(b)
            with self.subTest(change=change),self.assertRaises(ValueError):
                inspect(trial,BRIEF,TABLE,GOALS)

    def test_inspect_replays_intermediate_links_and_final_history(self):
        for change in ('anchor','missing','empty','final','forged'):
            trial=self.connect(self.b,self.c)
            saved=trial['review_chain']
            if change=='anchor':
                saved['anchor']=self.b
            elif change=='missing':
                saved['via'].pop()
            elif change=='empty':
                saved['via']=[]
            elif change=='final':
                trial['review']=deepcopy(self.d)
                trial['review']['question_history'].pop(0)
                reseal(trial['review'])
                trial['links']=links(trial['review'])
            else:
                saved['via'][0]=deepcopy(self.b)
                saved['via'][0]['pending']['claims']=[]
                reseal(saved['via'][0])
            with self.subTest(change=change),self.assertRaises(ValueError):
                inspect(trial,BRIEF,TABLE,GOALS)

    def test_relabeling_prior_words_is_not_a_fresh_reversal(self):
        # make() accepts retrospective annotation. It cannot supply a new reply for this handoff.
        raw=dict(id='correction',opening='登记可寄出。',turns=[])
        first=claim('old','opening','stated',raw['opening'])
        last=claim('new','opening','stated',raw['opening'],replaces=['old'])
        a=make(raw,dict(claims=[first],questions=[]))
        b=make(raw,dict(claims=[first,last],questions=[]),a)
        c=make(raw,dict(claims=[first,last],questions=[]),b)
        with self.assertRaisesRegex(ValueError,'本轮新增答复'):
            attach(BRIEF,b,links(b),older=attach(BRIEF,a,links(a)))
        with self.assertRaisesRegex(ValueError,'本轮新增答复'):
            attach(BRIEF,c,links(c),older=attach(BRIEF,a,links(a)),via=[b])


if __name__=='__main__':
    unittest.main(verbosity=2)
