"""Mentioning a prior pause in a standalone withdrawal does not renew the pause."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from reply_review import make


def transcript(text, quote=None, *, old='先不定', prior='defer'):
    a = dict(id='a',turn='opening',kind=prior,topic='who',quote=old,statement='原话')
    b = dict(id='b',turn='q',kind='withdraw',topic='who',quote=quote or text,statement='撤回',replaces=['a'])
    return make(dict(id='case',opening=old,turns=[dict(id='q',question='还有其他事吗？',reply=text)]),
                dict(claims=[a,b],questions=[]))


class ExplicitResume(unittest.TestCase):
    def test_standalone(self):
        for phrase in ['我撤回暂缓的要求。', '取消暂缓', '我现在收回之前先不定的说法！']:
            r = transcript(phrase)
            self.assertEqual((r['active'],r['replaced']),([],{'a':'b'}))
            self.assertFalse(r['adopted'] or r['frozen'])

    def test_open_questions_and_clips(self):
        for phrase, excerpt in [('应该撤回暂缓的要求吧。',None),('我撤回暂缓的要求？','我撤回暂缓的要求'),
                                ('我撤回暂缓的要求。','我撤回'), ('要不要撤回暂缓？',None),
                                ('如果来得及，我撤回暂缓的要求。','我撤回暂缓的要求')]:
            with self.assertRaisesRegex(ValueError,'未定'):
                transcript(phrase,excerpt)

    def test_cannot_cancel_real_decision(self):
        with self.assertRaisesRegex(ValueError,'未定'):
            transcript('我撤回暂缓的要求。',old='只发给登记人。',prior='stated')
        with self.assertRaisesRegex(ValueError,'未定'):
            transcript('我撤回暂缓的要求。',old='要不要先不定？')

    def test_release_mislabeled_as_hold(self):
        for text in ['我撤回暂缓的要求。', '取消之前的暂缓。', '不再暂缓。', '无需暂缓。']:
            row = dict(id='wrong',turn='opening',quote='暂缓',kind='defer',topic='when',statement='暂停')
            r = make(dict(id='case',opening=text,turns=[]),dict(claims=[row],questions=[]))
            self.assertEqual(r['pending']['tentative'], ['wrong'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
