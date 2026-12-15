"""Direct intake must keep doubtful evidence open before producing the first question."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from inquiry import scan, review


def draft():
    r = scan('本人可以领。家属应该也可以领吧？领完一份还能再领一份。','exercise')
    cards = dict(text_hash=r['text_hash'],known={'pickup':dict(source='S1',quote='本人可以领',
                 meaning='本人可领',status='given')},conflicts=[],decisions={})
    return r,cards


class Intake(unittest.TestCase):
    def test_uncertain_or_excluded(self):
        r,c = draft()
        for status in ['given','out']:
            c['known']['family']=dict(source='S2',quote='可以领',meaning='家属可领',status=status)
            with self.assertRaisesRegex(ValueError,'疑问'):
                review(r,c)
        c['known']['family']['status']='uncertain'
        c['settled']=['family']
        with self.assertRaisesRegex(ValueError,'已定'):
            review(r,c)

    def test_extra_reference(self):
        r,c = draft()
        c['known']['pickup']['also']=[dict(source='S2',quote='家属')]
        with self.assertRaises(ValueError):
            review(r,c)
        c['known']['pickup']['also']=[dict(source='S3',quote='还能再领一份')]
        self.assertEqual(review(r,c)['unlinked'],['S2'])

    def test_missing_source_and_multiple_questions(self):
        r,c = draft()
        item = c['decisions']['claim'] = dict(sources=['S2'],angle='代理',change='假如家属来领。',
               question='可以代领吗？可以代签吗？',options=['可领','不可领'],impact='谁能领取')
        with self.assertRaisesRegex(ValueError,'一问'):
            review(r,c)
        item['question']='可以代领吗？'
        result = review(r,c)
        self.assertEqual(result['unlinked'],['S3'])
        self.assertFalse(result['adopted'] or result['frozen'])
        c['settled']='claim'
        with self.assertRaises(ValueError):
            review(r,c)


if __name__=='__main__':
    unittest.main(verbosity=2)
