"""Check the proposed missing stage and its limits. No trial cases or user data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from inquiry import scan
from intake_effect import analyze,distinguish,example,page,stamped,suggest
from reply_review import make
from premises import Budget
from spec_only import digest


def suggestion(text,b=None):
    return suggest(text,scan(text,'exercise')['clauses'],b or Budget())


class Intake(unittest.TestCase):
    def test_time_budget_leaves_receipt_without_an_outgoing_question(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import inquiry,json
        with TemporaryDirectory() as folder:
            root=Path(folder)
            src=root/'raw.txt'
            src.write_text('登记场次后检查撞期。','utf-8')
            out=root/'unresolved'
            log=StringIO()
            args=['inquiry',str(src),'--origin','exercise','--out',str(out)]
            with patch.object(sys,'argv',args),patch('premises.Budget',return_value=Budget(1)),redirect_stdout(log):
                self.assertEqual(inquiry.main(),3)
            self.assertIn('保留未决',log.getvalue())
            link=json.loads((out/'evidence.json').read_text('utf8'))['intake']
            self.assertTrue(link['internal'])
            self.assertEqual(link['status'],'unknown')
            self.assertEqual(link['seal'],json.loads((out/link['report']).read_text('utf8'))['seal'])
            self.assertNotIn('？',(out/link['page']).read_text('utf8'))
            self.assertFalse((out/'next.md').exists())

    def test_fragmented_question_mark_stays_with_its_claim(self):
        from inquiry import review
        from reply_review import tentative_quote
        phrase='签字后可以交件'
        for ending in ['。？！','。 \n？','！\n?','… ？',';\t？']:
            text=phrase+ending
            r=scan(text,'exercise')
            self.assertTrue(tentative_quote(text,phrase))
            cards=dict(text_hash=r['text_hash'],conflicts=[],decisions={},known=dict(
                law=dict(status='given',source='S1',quote=phrase,meaning='可以交')))
            with self.assertRaisesRegex(ValueError,'原句含疑问'):
                review(r,cards)
        self.assertFalse(tentative_quote(phrase+'。明天谁值班？',phrase))

    def test_split_missing_from_text_and_provenance(self):
        for text in ['  给剧团记下借用服装的时间，看哪件赶不上下一场。','把借用仪器的时段录入，方便标出冲突。',
                     '给活动室排课，把各班来用的时间记进去，看看有没有撞期。']:
            r=suggestion(text)
            self.assertEqual(r['status'],'hypothesis')
            for k in ['entry','warning']:
                ref=r['signals'][0][k]
                self.assertEqual(text[ref['start']:ref['end']],ref['quote'])
            self.assertFalse(r['adopted'] or r['frozen'])
            self.assertEqual(page({},r).count('？'),1)
            self.assertIn('假设',page({},r))
            self.assertIn('敲定',page({},r))
            self.assertEqual(r['witness']['cost'],0)
            record=stamped(r,Budget())
            self.assertEqual(record.pop('seal'),digest(record))

    def test_no_automatic_decision_when_meaning_uncertain(self):
        for text in ['登记两本通讯录，看看名字重了没有。','把航班记进去，想知道赶不上转机。',
                     '把意见记下来，不同看法有冲突。','登记两班的时段。']:
            self.assertEqual(suggestion(text)['status'],'unmatched')
        for text in ['登记两班的时段，撞期也不提醒。','场次登记即生效，撞期马上提醒。',
                     '录入场次检查撞期。 \n？','登记后检查撞期，这条规则先放一放。',
                     '只看正式登记的借用时段，有冲突再说。','把排班时间登记下来，判断有没有冲突。上午的班另算。']:
            r=suggestion(text)
            self.assertEqual(r['status'],'review',text)
            self.assertNotIn('？',page({},r))
        r=suggestion('场次登记以后检查撞期。',Budget(1))
        self.assertEqual(r['status'],'unknown')
        self.assertNotIn('witness',r)

    def test_same_hold_in_structured_data_and_bound_history(self):
        opening='登记场次，核对撞期。'
        pause='这件事先不定。'
        m=dict(source=opening+'\n'+pause,entry='登记',warning='撞期',rows=example(),item='同一辆车')
        self.assertEqual(analyze(m,Budget())['status'],'review')
        a=dict(id='base',kind='context',topic='setup',quote=opening,turn='opening',statement=opening)
        h=dict(id='hold',kind='defer',topic='include',quote=pause,turn='t',statement=pause)
        data=dict(id='test',opening=opening,turns=[dict(id='t',question='算不算？',reply=pause)])
        review=make(data,dict(claims=[a,h],questions=[]))
        m['record']=dict(topic='include',anchors={'登记':'base','撞期':'base'},seal=review['seal'])
        r=analyze(m,Budget(),review)
        self.assertEqual(r['status'],'withheld')
        self.assertNotIn('？',page(m,r))
        m['record']['topic']='renamed'
        self.assertEqual(analyze(m,Budget(),review)['status'],'review')
        with self.assertRaisesRegex(ValueError,'一起提供'):
            analyze(m,Budget())

    def test_fixed_warning_and_bad_inputs(self):
        rows=example()
        rows.append(dict(rows[0],name='丙',id='c'))
        m=dict(source='登记后核对撞场。',entry='登记',warning='撞场',item='同一辆车',rows=rows)
        r=analyze(m,Budget())
        self.assertEqual(r['status'],'no_difference')
        self.assertNotIn('？',page(m,r))
        for bad in [dict(start=True),dict(end=2),dict(cost=0),dict(cost=1,stage='pending'),
                    dict(id='b'),dict(name='乙'),dict(stage='unknown')]:
            with self.assertRaises(ValueError):
                distinguish([dict(rows[0],**bad),rows[1]],Budget())


if __name__=='__main__':
    unittest.main(verbosity=2)
