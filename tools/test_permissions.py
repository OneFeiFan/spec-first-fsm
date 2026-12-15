"""Controlled Chinese conditions with independent truth and projection checks."""
from itertools import combinations,product
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]/'spec-first-fsm'
sys.path.insert(0,str(ROOT/'scripts'))
from inquiry import scan,review
from permissions import infer,page,one
from premises import Budget, Limit
from reply_review import tentative_quote
from learn_rules import check_quote


def parse(text,**kw):
    return infer(text,Budget(**kw))


class Meaning(unittest.TestCase):
    def test_two_directions(self):
        for note, v, other in [('只有会员才可以进馆。',True,False),('只要会员，就可以进馆。',False,True)]:
            r=parse(note)
            self.assertEqual(r['status'],'ambiguous')
            self.assertEqual(r['questions'][0]['when'],{'会员':v})
            self.assertEqual(r['contexts'][str(int(not v))]['permission']['进馆'],other)
            self.assertEqual(one(r).count('？'),1)

    def test_genuinely_excluded(self):
        r=parse('只有有卡才能借阅。只要已登记就能借阅。只要有卡就可以预约。')
        self.assertEqual((r['status'],r['excluded']),('excluded',1))
        h,=r['excluded_minimal']
        self.assertEqual(h['when'],{'有卡':False,'已登记':True})
        self.assertEqual(h['rules'],['S1','S2'])
        self.assertIn('没有卡',one(r))
        for k,restored in h['remove_one'].items():
            self.assertEqual(restored['facts'],h['when'])
            self.assertIn(k,restored['violates'])
            self.assertFalse((set(h['rules'])-{k})&set(restored['violates']))

    def test_inconsistent_even_before_facts(self):
        r=parse('只要能登记就不能登记。只要不能登记就能登记。')
        self.assertEqual(r['status'],'contradiction')
        self.assertEqual(r['excluded_minimal'][0]['when'],{})
        self.assertIsNone(one(r))

    def test_coupled_cycles(self):
        r=parse('只有能看展才能投票。只有能投票才能看展。')
        self.assertEqual(r['cycles'],[['投票','看展']])
        self.assertEqual(r['contexts']['0']['combinations'],2)
        self.assertTrue(all(len(q['coupled'])==1 for q in r['questions']))
        self.assertIn('环',page(r))
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_polarity_and_trigger(self):
        r=parse('只要有票就能看展。没有票就不能看展。')
        self.assertEqual(r['facts'],['有票'])
        self.assertEqual((r['status'],r['constant']),('same_here',{}))
        self.assertEqual(r['contexts']['0']['permission'],{'看展':False})
        r=parse('只要能办证就不能办证。')
        self.assertEqual(r['never_triggered'],['S1'])
        self.assertEqual(r['constant'],{'办证':False})

    def test_three_actions_raw_truth(self):
        r=parse('只要有票或者有邀请函就能进场。只有是会员并且已签到才能进场。'
                '只要能进场就能投票。只要能投票就不能补票。只要已签到就可以补票。')
        raw={}
        for invitation,ticket,member,arrived in product([False,True],repeat=4):
            state={'有邀请函':invitation,'有票':ticket,'是会员':member,'已签到':arrived}
            vals=[]
            for enter,vote,reissue in product([False,True],repeat=3):
                if ((ticket or invitation) and not enter or enter and not(member and arrived)
                        or enter and not vote or vote and reissue or arrived and not reissue):
                    continue
                vals.append(dict(进场=enter,投票=vote,补票=reissue))
            raw[tuple(sorted(state.items()))]=vals
        self.assertEqual(len(r['contexts']),sum(bool(v) for v in raw.values()))
        for row in r['contexts'].values():
            rows=raw[tuple(sorted(row['when'].items()))]
            self.assertEqual(row['combinations'],len(rows))
            for key,decision in row['permission'].items():
                known={x[key] for x in rows}
                self.assertEqual(decision,known.pop() if len(known)==1 else None)
        # Independently enumerate minimal impossible conjunctions.
        bad=set()
        candidates=[dict(k) for k,v in raw.items() if v]
        for n in range(5):
            for group in combinations(r['facts'],n):
                for vals in product([False,True],repeat=n):
                    q=frozenset(zip(group,vals))
                    if any(q<=d.items() for d in candidates) or any(h<=q for h in bad):
                        continue
                    bad.add(q)
        self.assertEqual(bad,{frozenset(h['when'].items()) for h in r['excluded_minimal']})


class Text(unittest.TestCase):
    def test_ambiguous_or_questions(self):
        for text in ['请问刷卡就能看展','小孙说有票就能看展。','旧规定写着“请阅读。刷卡就能看展。撤销。”',
                     '出示票根就能看展\n？','只有管理员或者主管签字才能看展。','只要能耗达标就能领取。','刷卡就能看展，对吗？',
                     '刷卡就能看展吧。','只要刷卡才可以看展。','只有持卡就可以登记。','刷卡才不能看展。']:
            with self.subTest(text=text):
                r=parse(text)
                self.assertTrue(r['manual'])
                self.assertFalse(r['rules'])
                self.assertIsNone(one(r))

    def test_partial_file_with_offsets(self):
        text='  刷卡就能领取。 \r\n应该可以领取吧？'
        r=parse(text)
        self.assertEqual(r['status'],'partial')
        self.assertIsNone(one(r))
        self.assertTrue(r['questions'])
        for row in r['manual']+r['rules']:
            self.assertEqual(row['quote'],text[row['start']:row['end']])

    def test_ending_qualifies_the_excerpt(self):
        for text in ('刷卡就能进馆，对吗？','刷卡就能进馆\n？','刷卡就能进馆,是吧?','刷卡就能进馆，行吗','刷卡就能进馆。是这样吗？'):
            self.assertTrue(tentative_quote(text,'刷卡就能进馆'))
            self.assertFalse(parse(text)['rules'])
            with self.assertRaisesRegex(ValueError,'未定'):
                check_quote(text,'刷卡就能进馆',Budget())
            record=scan(text,'exercise')
            row=dict(source='S1',quote='刷卡就能进馆',meaning='给定',status='given')
            with self.assertRaisesRegex(ValueError,'疑问'):
                review(record,dict(text_hash=record['text_hash'],conflicts=[],known={'q':row},decisions={}))
        for text in ['刷卡就能进馆，另外能退卡吗？','刷卡就能进馆。过期怎么办？']:
            self.assertFalse(tentative_quote(text,'刷卡就能进馆'))

    def test_cli_utf8_and_limit(self):
        with TemporaryDirectory() as td:
            p=Path(td)
            text='甲就能读书。\r\n乙就能还书。'
            raw=text.encode('utf-8-sig')
            (p/'raw.txt').write_bytes(raw)
            proc=subprocess.run([sys.executable,'-I','-B','-X','utf8',ROOT/'scripts/permissions.py',
                                  '--file',p/'raw.txt','--out',p/'out'],capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertEqual(raw,(p/'out/source.txt').read_bytes())
            r=json.loads((p/'out/permission.json').read_text('utf8'))
            self.assertEqual(r['status'],'ambiguous')
            self.assertEqual(page(r).count('？'),1)
        with self.assertRaises(Limit):
            parse('甲就能借。',work=1)


if __name__=='__main__':
    unittest.main(verbosity=2)
