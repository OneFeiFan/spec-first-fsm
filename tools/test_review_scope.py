"""Synthetic one-topic probes over local reply reviews."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from reply_review import make
from review_scope import check
from spec_only import digest


def claim(key, text, kind='stated', topic='recipient', turn='second', **extra):
    return dict(id=key, turn=turn, quote=text, statement=text, topic=topic, kind=kind, **extra)


def review(reply, *rows, **extra):
    data = dict(id='desk', opening='有领取单。', turns=[dict(id='second', question='交给谁？', reply=reply)])
    base = claim('base', data['opening'], 'context', 'form', 'opening')
    return make(data, dict(claims=[base, *rows], questions=[], **extra))


def model(r, topic='recipient', **links):
    return dict(source=r['data']['opening'] + '\n' + r['data']['turns'][0]['reply'],
                record=dict(seal=r['seal'], topic=topic, anchors=links or {'领取单': 'base'}))


def probe(r, topic='recipient', **links):
    m = model(r, topic, **links)
    return check(m, r, list(m['record']['anchors']))


class ScopeTests(unittest.TestCase):
    def test_optional_pair_and_nonempty_literal_quotes(self):
        m = dict(source='有领取单。')
        result = check(m, None, ['领取单', '领取单'])
        self.assertEqual((result['state'], result['probe']), ('unbound', True))
        self.assertTrue(result['conditional'] and result['warnings'])
        self.assertFalse(result['adopted'] or result['frozen'])
        for anchors in ([], [' '], ['领取人'], ['领取单', None]):
            with self.subTest(anchors=anchors), self.assertRaises(ValueError):
                check(m, None, anchors)
        for data, r in [(dict(m, record=None), None), (m, {})]:
            with self.assertRaisesRegex(ValueError, '一起'):
                check(data, r, ['领取单'])

    def test_rebuild_and_bind_the_precise_version(self):
        r = review('交给本人。', claim('a', '交给本人。'))
        m = model(r)
        other = make(dict(r['data'], id='other'), dict(claims=r['claims'], questions=[]))
        with self.assertRaisesRegex(ValueError, '版本'):
            check(m, other, ['领取单'])
        tampered = deepcopy(r)
        tampered['active'].remove('a')
        tampered.pop('seal')
        tampered['seal'] = digest(tampered)
        with self.assertRaisesRegex(ValueError, '重建'):
            probe(tampered)
        for source in ('有领取单。', '有领取单。\n交给谁？\n交给本人。', '有领取单。\n\n交给本人。'):
            with self.assertRaisesRegex(ValueError, '换行'):
                check(dict(m, source=source), r, ['领取单'])

    def test_complete_binding_and_single_origin_per_excerpt(self):
        r = review('交给本人。', claim('a', '交给本人。', also=[dict(turn='opening', quote='领取单。')]))
        m = model(r, 'when', 领取单='a', 本人='a')
        result = check(m, r, ['领取单', '本人', '本人'])
        self.assertEqual((result['state'], result['probe']), ('new', True))
        for anchors in (['本人'], ['本人', '领取单', '交给']):
            with self.assertRaisesRegex(ValueError, '所有引文'):
                check(m, r, anchors)
        for excerpt, key in [('单。\n交给', 'a'), ('本人', 'base'), ('交给谁', 'a'), ('有领取单', 'a')]:
            with self.subTest(excerpt=excerpt), self.assertRaises(ValueError):
                probe(r, **{excerpt: key})

    def test_withdrawn_and_replaced_claims_are_unavailable(self):
        a = claim('a', '交给本人。')
        for kind, expected in [('withdraw', 'pending'), ('stated', 'decided')]:
            r = review('交给本人。改了。', a, claim('b', '改了。', kind, replaces=['a']))
            with self.assertRaisesRegex(ValueError, '失效'):
                probe(r, 本人='a')
            self.assertEqual(probe(r)['state'], expected)
            if kind == 'withdraw':
                with self.assertRaisesRegex(ValueError, '失效'):
                    probe(r, 改了='b')

    def test_topic_check_is_independent_of_the_selected_quotes(self):
        for kind, text, state in [('stated', '交给本人。', 'decided'), ('scope', '只管交接。', 'scope'),
                                  ('outside', '不管代领。', 'outside'), ('defer', '先不定。', 'deferred')]:
            with self.subTest(kind=kind):
                r = review(text, claim('a', text, kind))
                result = probe(r)
                self.assertEqual((result['state'], result['probe']), (state, False))
                self.assertFalse(result['adopted'] or result['frozen'])
                if kind in ('outside', 'defer'):
                    self.assertFalse(probe(r, 'when', **{text: 'a'})['probe'])

    def test_conflicts_and_reviewed_compatible_clauses(self):
        rows = [claim('a', '本人领。'), claim('b', '需要签名。')]
        text = '本人领。需要签名。'
        r = review(text, *rows)
        self.assertEqual(probe(r)['state'], 'conflict')
        self.assertFalse(probe(r, 'when', 本人='a')['probe'])
        r = review(text, *rows, compatible=dict(recipient=dict(refs=['a', 'b'], reason='身份与手续')))
        self.assertEqual(probe(r)['state'], 'decided')

    def test_false_pause_or_decision_needs_review(self):
        for text, kind in [('还没想好。', 'defer'), ('暂缓？', 'defer'), ('不要暂缓。', 'defer'),
                           ('可能交给本人。', 'stated'), ('暂缓。', 'context')]:
            with self.subTest(text=text):
                result = probe(review(text, claim('a', text, kind)))
                self.assertEqual((result['state'], result['probe']), ('review', False))

    def test_hypotheses_do_not_close_pending_items_or_gaps(self):
        for kind in ('uncertain', 'reported', 'proposal'):
            r = review('本人领。周末例外。', claim('a', '本人领。', kind))
            result = probe(r, 本人='a')
            self.assertEqual((result['state'], result['probe']), ('pending', True))
            self.assertTrue(result['conditional'])
            self.assertEqual(result['pending'], r['pending'])
            self.assertIn('未被引用', ''.join(result['warnings']))


if __name__ == '__main__':
    unittest.main()
