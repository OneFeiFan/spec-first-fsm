"""Check selective synthesis across incomplete, complete and silent evidence streams."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'))
from possibilities import explore, brief


class Gaps(unittest.TestCase):
    def test_direct_and_held(self):
        text='想查出哪些样本已经归档。'
        result=explore(dict(source=text))['evidence']
        self.assertIn('相应记录', result['note'])
        self.assertEqual(result['collisions']['any']['status'], 'split')
        self.assertEqual(result['space']['status'],'review')
        self.assertNotIn('evidence',explore(dict(source=text+'这件事先不讨论。')))
        self.assertNotIn('evidence',explore(dict(source='把卡片发出去。')))

    def test_aggregation_and_closed(self):
        data=dict(source='判断邮袋到达。',evidence=dict(anchor='到达',grounds=['柜台扫码','本人签收']))
        out=explore(data)
        result=out['evidence']
        self.assertIn('一项成立',brief(out))
        self.assertEqual(result['space']['status'],'ask')
        self.assertEqual(len(result['ambiguous']),1)
        self.assertTrue(all(r['collisions'] for r in result['collisions'].values()))
        data['evidence'].update(meaning='all',closed=['本人签收','柜台扫码'])
        result=explore(data)['evidence']
        self.assertFalse(result['collisions'])
        self.assertFalse(result['ambiguous'])
        self.assertFalse(result['space']['ranked'])

    def test_deferred_question_does_not_reenter(self):
        for note in ['是否归档，以后再说。','登记和分配暂缓，别问。','登记后分配，先放一放。']:
            result = explore(dict(source=note))
            self.assertFalse(result['analogies']['suggested'])
            self.assertEqual(result['status'], 'review')
            self.assertNotIn('evidence', result)
            self.assertIn('暂缓', brief(result))
        active = explore(dict(source='先登记再分配。是否交接？'))
        self.assertTrue(active['analogies']['suggested'])
        self.assertIn('evidence', active)

    def test_partial_and_constraints(self):
        data=dict(source='核对邮袋。',evidence=dict(anchor='核对',grounds=['签收','扫码'],closed=['扫码']))
        result=explore(data)['evidence']
        for collision in result['collisions'].values():
            self.assertEqual(collision['extra_keys'],[[1]])
        data['evidence']['closed']=['未声明']
        with self.assertRaises(ValueError):
            explore(data)


if __name__ == '__main__':
    unittest.main()
