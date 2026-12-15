"""Test the observable and the interview across complete observations and ambiguous fields."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from balance_oracle import gap as flow
import balance_rules as br
import interview
from premises import Budget,Limit
from reply_review import make


def sample():
    return dict(source='一户一天。借走工具，交还工具，写明工位，区分已验和待验。',boundary='一户一天',
                unit=dict(name='件工具',anchor='工具'),need=dict(name='借走',anchor='借走'),
                credit=dict(name='交还',anchor='交还'),fields=dict(place=dict(name='工位',anchor='工位')),
                rows=dict(a={'place':'甲'},b={'place':'乙'}),
                stages=dict(final=dict(name='已验',anchor='已验'),wait=dict(name='待验',anchor='待验')),
                examples={})


class Balance(unittest.TestCase):
    def test_no_phantom_evidence_or_extra_question(self):
        m=sample()
        for row in m['stages'].values():
            row.update(count=False)
        self.assertIn('还没有核对算例',br.page(m,br.solve(m,Budget())))
        m['source']+='一户一天可以吗？'
        m['boundary']='一户一天可以吗？'
        with self.assertRaisesRegex(ValueError,'不含问句'):
            br.solve(m,Budget())

    def test_compressed_laws_match_integer_max_flow(self):
        m=sample()
        # Two demand types, two stages of credit per type. Enumerate these small counts only.
        tests=0
        for split,yes,no in product([False,True],repeat=3):
            key=['place'] if split else []
            stages=[s for s,v in zip(['final','wait'],[yes,no]) if v]
            edges=[(i,j) for i in range(2) for j in range(4)
                   if (not split or i==j//2) and (yes,no)[j%2]]
            for demand in product(range(3),repeat=2):
                for returned in product(range(2),repeat=4):
                    e=dict(need=[[k,n] for k,n in zip('ab',demand) if n],
                           credit=[[('a','b')[i//2],('final','wait')[i%2],n]
                                   for i,n in enumerate(returned) if n])
                    self.assertEqual(br.gap(m['rows'],key,stages,e),flow(edges,demand,returned))
                    tests+=1
        self.assertEqual(tests,1152)

    def test_one_unit_separates_each_distinct_behavior(self):
        m=sample()
        r=br.solve(m,Budget())
        # Eight syntactic choices. Two counting nothing are the same total.
        self.assertEqual((r['examined'],r['distinct']),(8,7))
        for k,left in enumerate(r['worlds']):
            for right in r['worlds'][k+1:]:
                self.assertTrue(any((left in p['yes'])!=(right in p['yes']) for p in r['probes'].values()))

    def test_coinciding_keys_remain_distinct_rules(self):
        m=sample()
        m['source']+='各工位记颜色。'
        m['fields']['color']=dict(name='标色',anchor='颜色')
        m['rows']['a']['color']='红'
        m['rows']['b']['color']='黄'
        r=br.solve(m,Budget())
        self.assertEqual((r['examined'],r['distinct']),(16,7))
        self.assertEqual(sorted(len(row['separate']) for row in r['forms'].values()),[1,1,1,3,3,3,4])

    def test_opposite_records_inconsistent_repair_is_never_automatic(self):
        m=sample()
        m['source']+='甲借一乙还一已验仍差一。另一次甲借一乙还一已验已齐。'
        for k,v,q in [('first',1,'甲借一乙还一已验仍差一'),('next',0,'另一次甲借一乙还一已验已齐')]:
            m['examples'][k]=dict(br.case('a','b','final'),anchor=q,gap=v)
        r=br.solve(m,Budget())
        self.assertEqual(r['status'],'conflict')
        self.assertEqual([e['drop'] for e in r['diagnosis']['repairs']],[['first'],['next']])
        self.assertFalse(r['worlds'] or r['adopted'] or r['frozen'])
        self.assertNotIn('？',br.page(m,r))

    def test_keep_scope_and_ask_one_thing(self):
        m=sample()
        m['stages']['final']['count']=True
        m['source']+='已验就可以抵。'
        m['stages']['final']['anchor']='已验就可以抵'
        r=br.solve(m,Budget())
        self.assertEqual(len(r['worlds']),4)
        d=interview.start(m,r,Budget(),max_cost=2)
        self.assertEqual(d['plan']['worst_cost'],2)
        self.assertEqual(d['shown']['text'].count('？'),1)
        ans=dict(interview.answer_card(d),quote='这条先不定',origin='user',meaning='defer',why='明确暂缓')
        parked=interview.continue_with(m,r,d,ans,Budget())
        self.assertEqual(parked['status'],'blocked')
        self.assertEqual(parked['left'],d['left'])
        self.assertEqual(len(parked['deferred']),1)
        for _ in range(2):
            self.assertEqual([d['shown']['witnesses'][x]['gap'] for x in ('yes','no')],[0,1])
            ans=dict(interview.answer_card(d),quote='1',origin='exercise',meaning='yes',why='仅演练')
            d=interview.continue_with(m,r,d,ans,Budget())
        self.assertEqual((d['status'],d['spent'],len(d['left'])),('same',2,1))
        self.assertIn('模拟答复',interview.render(m,d))
        self.assertFalse(d['adopted'])

    def test_deferral_or_report_does_not_select_a_fact(self):
        m=sample()
        m['stages']['wait']['count']=False
        m['source']+='这个问题先不定。'
        anchors=[m['boundary']]+[m[k]['anchor'] for k in ['unit','need','credit']]
        anchors.extend(row['anchor'] for row in [*m['fields'].values(),*m['stages'].values()])
        claims=[dict(id=x,statement=x,topic=x,quote=x,turn='opening',
                     kind='reported' if x=='待验' else 'context') for x in anchors]
        claims.append(dict(id='hold',topic='balance',statement='暂缓',kind='defer',turn='opening',quote='先不定'))
        review=make(dict(id='pause',opening=m['source'],turns=[]),dict(claims=claims,questions=[]))
        m['record']=dict(topic='balance',anchors={x:x for x in anchors},seal=review['seal'])
        r=br.solve(m,Budget(),review)
        self.assertEqual(r['status'],'withheld')
        self.assertNotIn('worlds',r)
        m['record']['topic']='another'
        with self.assertRaisesRegex(ValueError,'明确陈述'):
            br.solve(m,Budget(),review)

    def test_limit_never_reports_same(self):
        with self.assertRaises(Limit):
            br.solve(sample(),Budget(work=3))


if __name__=='__main__':
    unittest.main(verbosity=2)
