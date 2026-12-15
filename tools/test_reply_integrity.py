"""Offline checks for cross-turn answers and their literal evidence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from reply_binding import validate_material
from reply_review import make, tentative_quote


def claim(quote, key='answer', topic='quota', kind='stated', turn='next', **extra):
    return dict(id=key, topic=topic, kind=kind, turn=turn, quote=quote, statement=quote, **extra)


class QuoteTests(unittest.TestCase):
    def test_all_occurrences_and_touched_clauses(self):
        for text, quote in [
            ('提交即占。可能提交即占。', '提交即占'),
            ('对，对，对？', '对，对'),  # Overlapping matches
            ('提交即占名额吗？后面再说。', '提交即占'),
            ('提交即占?通知照旧。', '提交即占'),
            ('提交即占？通知照旧。', '提交即占？通知照旧'),
            ('提交即占吧。通知照旧。', '提交即占吧。通知照旧'),
            ('提交即占。通知照旧吧。', '提交即占。通知'),
        ]:
            with self.subTest(text=text, quote=quote):
                self.assertTrue(tentative_quote(text, quote))
        for mark in '，。；？！,;?!.\n':
            text = '可能发短信' + mark + '提交即占' + ('。' if mark in '？?' else mark) + '收费吗？'
            with self.subTest(mark=mark):
                self.assertFalse(tentative_quote(text, '提交即占'))

    def test_impossibility_and_double_negation(self):
        self.assertFalse(tentative_quote('新生不可能已毕业。', '新生不可能已毕业'))
        self.assertTrue(tentative_quote('新生不可能已毕业。', '可能已毕业'))
        for text in ('不是不可能', '并非不可能', '不可能不去', '我猜不可能', '不可能吧。', '不可能？'):
            with self.subTest(text=text):
                self.assertTrue(tentative_quote(text, '不可能'))


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(id='booking', opening='允许预约。', turns=[])
        self.start = claim('允许预约。', 'start', 'book', turn='opening')
        self.q = dict(topic='quota', refs=['start'], change='只剩一个名额。',
                      question='提交即占名额吗？', options=['是', '否'], impact='后来的申请能否成功')
        self.first = make(self.data, dict(claims=[self.start], questions=[self.q]))

    def update(self, text, *claims, close=('answer',)):
        turn = dict(id='next', question=self.q['question'], reply=text)
        annot = dict(claims=[self.start, *claims], questions=[])
        if close is None:
            annot['questions'] = [self.q]
        else:
            annot['followup'] = dict(quota=dict(claims=list(close), reason='本轮已答复'))
        return make(dict(self.data, turns=[turn]), annot, self.first)

    def test_topic_and_turn_must_belong_to_the_answer(self):
        notice = claim('通知用短信。', 'msg', 'notice')
        with self.assertRaisesRegex(ValueError, '同一主题'):
            self.update('通知用短信。', notice, close=['msg'])
        with self.assertRaisesRegex(ValueError, '新增轮次'):
            self.update('通知用短信。', claim('允许预约。', turn='opening'), notice)
        with self.assertRaisesRegex(ValueError, '同一主题'):
            self.update('通知用短信。提交即占。', notice, claim('提交即占。'), close=['msg', 'answer'])
        kept = self.update('通知用短信。', notice, close=None)
        self.assertEqual(kept['pending']['questions'], ['quota'])

    def test_reused_turn_id_cannot_make_old_claims_new(self):
        repeated = dict(id='opening', question=self.q['question'], reply=self.data['opening'])
        annot = dict(claims=[self.start, claim('允许预约。', turn='opening')], questions=[],
                     followup=dict(quota=dict(claims=['answer'], reason='旧轮次重标')))
        with self.assertRaisesRegex(ValueError, '重复'):
            make(dict(self.data, turns=[repeated]), annot, self.first)

    def test_new_answer_rebuilds_and_conflict_stays_open(self):
        done = self.update('提交即占。', claim('提交即占。'))
        self.assertFalse(any(done['pending'].values()))
        self.assertEqual(done['question_history'][0]['question'], self.q)
        validate_material(done)
        args = ('提交即占。提交不占。', claim('提交即占。'), claim('提交不占。', 'other'))
        with self.assertRaisesRegex(ValueError, '冲突'):
            self.update(*args)
        self.assertIn('quota', self.update(*args, close=None)['conflicts'])

    def test_merge_keeps_the_named_destination(self):
        move = dict(quota=dict(to='order', reason='合并核对先后顺序'))
        annot = dict(claims=[self.start], questions=[], followup=move)
        with self.assertRaisesRegex(ValueError, '保留问题'):
            make(self.data, annot, self.first)
        annot['questions'] = [dict(self.q, topic='order', question='谁先取得名额？')]
        kept = make(self.data, annot, self.first)
        self.assertEqual(kept['pending']['questions'], ['order'])
        self.assertEqual(kept['question_history'][0]['move'], move['quota'])

    def test_uncertain_evidence_can_stay_pending_but_cannot_close(self):
        for kind in ('stated', 'outside', 'scope'):
            for text, row in [
                ('提交即占。提交即占？', claim('提交即占', kind=kind)),
                ('提交即占。可能只在当天。', claim('提交即占。', kind=kind,
                                           also=[dict(turn='next', quote='只在当天')])),
            ]:
                with self.subTest(kind=kind, text=text):
                    self.assertEqual(self.update(text, row, close=None)['pending']['tentative'], ['answer'])
                    with self.assertRaisesRegex(ValueError, '明确回答'):
                        self.update(text, row)

    def test_only_explicit_pause_parks_the_question(self):
        for quote in ('暂缓。', '名额先不定。'):
            held = self.update(quote, claim(quote, kind='defer'))
            self.assertEqual(held['pending']['claims'], ['answer'])
            self.assertEqual(held['pending']['questions'], [])
        for text in ('还没想好。', '通知用短信。', '暂缓？', '听说暂缓。', '不要暂缓。'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '明确回答'):
                self.update(text, claim(text, kind='defer'))

    def test_tentative_replacement_and_pause_preserve_confirmed_decisions(self):
        for kind in ('withdraw', 'stated', 'scope', 'outside', 'defer'):
            text = '暂缓。' if kind == 'defer' else '取消预约？'
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, '撤回|撤销'):
                self.update(text, claim(text, kind=kind, topic='book', replaces=['start']), close=None)
        cancel = claim('取消预约。', kind='withdraw', topic='book', replaces=['start'])
        with self.assertRaisesRegex(ValueError, '撤回'):
            self.update('取消预约。可能从明天起。',
                        dict(cancel, also=[dict(turn='next', quote='从明天起')]), close=None)
        closed = self.update('取消预约。名额也不再占用。', cancel,
                             claim('名额也不再占用。', 'released'), close=['released'])
        self.assertEqual(closed['replaced'], {'start': 'answer'})


if __name__ == '__main__':
    unittest.main()
