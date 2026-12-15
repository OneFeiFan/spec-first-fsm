"""Only new cross-entry evidence guardrails. No actual approvals."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from learn_rules import check_quote
from premises import Budget
from reconcile import validate

try:
    import z3
except ImportError:
    z3 = None
else:
    from discover import answers, next_page, project_scope, update


class Statements(unittest.TestCase):
    def test_check_quote_in_learning(self):
        check_quote('新生不可能已毕业。年龄不确定。', '新生不可能已毕业', Budget())
        for source, quote in [('领队能办吧。下次另约。', '领队能办吧。下次另约。'),
                              ('确定能办。能办？', '能办'), ('x? y.', 'x')]:
            with self.assertRaisesRegex(ValueError, '未定'):
                check_quote(source, quote, Budget())

    def test_rollback_is_not_a_side_effect_of_postponement(self):
        old = dict(id='old', test=['and', '$send', '$title'], status='given',
                   basis=[dict(turn='opening', quote='通知要带标题')])
        data = dict(id='notice', opening='通知要带标题。', turns=[
            dict(id='more', question='确认变化？', reply='先不定。可能撤销。是否撤销？')])
        new = dict(id='new', test=old['test'], status='defer', replaces=['old'],
                   basis=[dict(turn='more', quote='先不定')])
        m = dict(data=data, axes=dict(send='发送', title='有标题'), rules=[old, new], questions={})
        with self.assertRaisesRegex(ValueError, '暂缓'):
            validate(m, None)
        new.update(status='withdraw', basis=[dict(turn='more', quote='撤销')])
        with self.assertRaisesRegex(ValueError, '未定'):
            validate(m, None)
        data['turns'][0]['reply'] = '撤销原先的通知要求。'
        new['test'] = '$send'
        with self.assertRaisesRegex(ValueError, '一部分'):
            validate(m, None)
        new['test'] = old['test']
        self.assertFalse(validate(m, None)[1])


@unittest.skipUnless(z3, '也请在装有 z3-solver 的环境检查确认入口')
class Choice(unittest.TestCase):
    def args(self, text, **kw):
        return SimpleNamespace(quote=text, **dict(dict.fromkeys(
            ('choose', 'once', 'approve', 'undo', 'defer', 'other', 'scope')), **kw))

    def test_pick_vs_free_answer(self):
        prev = dict(history=[], result=dict(status='ask', questions=[dict(id='x.a', options=['yes', 'no'])]))
        text = '应该是1来着'
        with self.assertRaisesRegex(ValueError, '未定'):
            update(prev, self.args(text, choose='x.a=yes'))
        log = update(prev, self.args(text, other='x.a'))
        self.assertEqual(answers(log)['other']['x.a']['quote'], text)
        self.assertFalse(answers(log)['picks'])
        ok = update(prev, self.args('第一项，就这样。', choose='x.a=yes'))
        self.assertEqual(answers(ok)['picks']['x.a']['choice'], 'yes')

    def test_no_laundering_legacy_picks(self):
        record = dict(history=[dict(op='picks', id='t.a', choice='yes', quote='能办吧。下次另约。')])
        with self.assertRaisesRegex(ValueError, '旧选择'):
            project_scope(record, '我同意使用这份规则')
        record['history'].append(dict(op='undo', id='t.a', quote='撤销上一条'))
        project_scope(record, '我同意使用这份规则')
        for quote in ['未批准。', '拒绝批准', '请确认', '听说已经批准', '同意吧。再说。', '不认可。', '可以冻结吗？']:
            with self.assertRaises(ValueError, msg=quote):
                project_scope(record, quote)

    def test_hidden_deferred_issue(self):
        hist = [dict(op='deferred', id='x.a', quote='暂缓')]
        r = dict(status='review', questions=[], stale_picks=[], held_outside=['x.a'])
        prev = dict(result=r, answers=answers(hist), history=hist)
        self.assertIn('暂缓', next_page(None, r)[0])
        with self.assertRaisesRegex(ValueError, '暂缓'):
            project_scope(prev, '同意')
        log = update(prev, self.args('撤销暂缓。', undo='x.a'))
        self.assertFalse(answers(log)['deferred'])


if __name__ == '__main__':
    unittest.main()
