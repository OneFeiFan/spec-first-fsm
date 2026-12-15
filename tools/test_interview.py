"""Question timing, joint record completions and exact answer binding."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
import attribute_explore
import learn_rules
from contrast import read
from interview import answer_card, start, continue_with, reword, render
from premises import Budget, Limit
from question_sources import translate


def respond(m, r, d, value, text='参考答复', **kw):
    reply = answer_card(d)
    reply.update(origin='exercise', meaning=value, quote=text, why='教学用，已逐句核对')
    reply.update(kw)
    return continue_with(m, r, d, reply, Budget())


def equality():
    return dict(source='影印记录和原件记录总是一致。上次办成。新申请缺原件。', attributes={
        'a': ['有原件', '无原件'], 'b': ['有复印件', '无复印件']},
        ask=dict(anchor='办成', question='准予办理吗？', yes='可以', no='不可以'),
        records=[dict(id='old', known={}, outcome=True, quote='上次办成')],
        case=dict(known={'a': False}, quote='新申请缺原件'),
        rules=[dict(id=k, when={'a': v, 'b': not v}, then=None,
                    quote='影印记录和原件记录总是一致') for k, v in [('one', True), ('two', False)]])


def ticket():
    return dict(source='有票的可以进去。没有票的还没讨论清楚。入口情况待查。', attributes={
        'ticket': ['有票', '无票']},
        ask=dict(anchor='进去', question='允许进去吗？', yes='可以', no='不可以'),
        records=[], case=dict(known={}, quote='入口情况待查'),
        rules=[dict(id='yes', when={'ticket': True}, then=True, quote='有票的可以进去')])


class Records(unittest.TestCase):
    def test_identical_checks_are_not_independent(self):
        m = equality()
        r = attribute_explore.solve(m, Budget())
        a, b = 'record:old:a', 'record:old:b'
        work = translate(m, r, Budget(), terms=dict(consult=[a, b]))
        table = work['model']['questions']
        pairs = {tuple(table[q]['replies'][k][0] for q in (a, b)) for k in work['origins']}
        self.assertEqual(pairs, {('yes', 'yes'), ('no', 'no')})
        self.assertEqual(len(work['origins']), 4)
        self.assertEqual(len(r['worlds']), 3)
        held = start(m, r, Budget(), terms=dict(deferred=[a], consult=[b]))
        self.assertEqual(held['status'], 'blocked')
        self.assertIn(b, held['plan']['protected'])
        with self.assertRaises(Limit):
            translate(m, r, Budget(), capacity=3, terms=dict(consult=[a, b]))

    def test_need_fact_before_policy(self):
        m = ticket()
        r = attribute_explore.solve(m, Budget())
        d = start(m, r, Budget(), max_cost=4, terms={
            'cost_basis': '查验一项，定规则三项，教学假设', 'costs': {'fact:ticket': 1, 'policy': 3}})
        self.assertEqual(d['plan']['next'], 'fact:ticket')
        self.assertIn('policy', d['plan']['unavailable'])
        self.assertEqual(d['plan']['worst_cost'], 4)
        a = respond(m, r, d, 'yes', '有票')
        self.assertEqual((a['status'], a['spent'], a['result']), ('same', 1, 'yes'))
        c = respond(m, r, d, 'no', '无票', origin='record')
        self.assertIn('无票', render(m, c))
        self.assertEqual(c['plan']['next'], 'policy')
        self.assertEqual(respond(m, r, c, 'no', '无票进不去')['spent'], 4)
        self.assertEqual(respond(m, r, c, 'no', '不可以', origin='record')['status'], 'review')
        self.assertEqual(respond(m, r, d, 'no', '2')['status'], 'review')
        self.assertEqual(respond(m, r, d, 'yes', '无票')['status'], 'review')

    def test_out_of_scope_replies(self):
        m = ticket()
        r = attribute_explore.solve(m, Budget())
        d = start(m, r, Budget(), mode='greedy')
        parked = respond(m, r, d, 'defer', '先不定')
        self.assertEqual((parked['left'], parked['deferred']), (d['left'], ['fact:ticket']))
        self.assertEqual(parked['status'], 'blocked')
        for reply, effect in [('没查到', 'no'), ('应该有的吧', 'yes'), ('听说有', 'yes'),
                              ('我说错了', 'no'), ('另一种做法', 'other'), ('好像有', 'defer')]:
            later = respond(m, r, d, effect, reply)
            self.assertEqual((later['status'], later['left']), ('review', d['left']))
            self.assertEqual(later['history'][0]['quote'], reply)
            self.assertFalse(later['shown'] or later['adopted'] or later['frozen'])
        self.assertFalse(d['history'])

    def test_stale_sources(self):
        m = ticket()
        r = attribute_explore.solve(m, Budget())
        d = start(m, r, Budget())
        for change in [{'question': 'policy'}, {'previous': 'other'}]:
            with self.assertRaisesRegex(ValueError, '上一问'):
                respond(m, r, d, 'yes', '有票', **change)
        changed = deepcopy(d)
        changed['max_cost'] = 999
        with self.assertRaisesRegex(ValueError, '已变化'):
            respond(m, r, changed, 'yes', '有票')
        self.assertEqual(respond(m, r, d, 'no', '无票', shown='您是会员吗')['status'], 'review')
        r['contexts'].reverse()
        with self.assertRaisesRegex(ValueError, '已变化'):
            respond(m, r, d, 'yes', '有票')


class History(unittest.TestCase):
    def test_conditional_prefixes(self):
        m = read(ROOT / 'assets' / 'induction' / 'map.json')
        r = learn_rules.solve(m, Budget())
        d = start(m, r, Budget(), max_cost=3)
        self.assertEqual(len(d['left']), 6)
        self.assertEqual(d['plan']['worst_cost'], 3)
        prompt = d['shown']['prompt']
        rewrite = dict(previous=d['seal'], question=d['plan']['next'], situation='已出示预约码并领到一份。',
                       ask='可以再领一张吗？', yes=prompt['yes'], no=prompt['no'], why='说明这是同一位访客')
        with self.assertRaisesRegex(ValueError, '交换'):
            reword(d, dict(rewrite, yes=prompt['no'], no=prompt['yes']))
        new = reword(d, rewrite)
        self.assertEqual((new['spent'], new['parent']), (0, d['seal']))
        self.assertEqual(respond(m, r, new, 'yes', '2')['status'], 'review')
        self.assertEqual(respond(m, r, new, 'yes', '1')['status'], 'ask')
        self.assertEqual(respond(m, r, new, 'yes', '应该是1来着')['status'], 'review')
        after = respond(m, r, new, 'no', '2')
        self.assertEqual(after['shown']['prompt']['steps'], ['take'])
        end = respond(m, r, after, 'no', '2')
        self.assertEqual((end['spent'], end['status']), (2, 'same'))
        self.assertIn('模拟', render(m, end))
        later = respond(m, r, after, 'yes', '1')
        self.assertEqual(later['shown']['prompt']['steps'], ['take', 'take'])
        self.assertEqual(later['plan']['worst_cost'], 1)
        self.assertTrue(later['shown']['witnesses']['no']['trace'][0]['allow'])
        self.assertEqual(respond(m, r, later, 'no', '2')['status'], 'same')
        cap = start(m, r, Budget(), max_cost=2)
        self.assertEqual((cap['status'], cap['shown']), ('unknown', None))


class Counterexamples(unittest.TestCase):
    def test_review_combined_replies_and_exercise(self):
        m = ticket()
        r = attribute_explore.solve(m, Budget())
        d = start(m, r, Budget())
        after = respond(m, r, d, 'no', '无票')
        self.assertIn('演练中假设', render(m, after))
        self.assertNotIn('已核实', render(m, after))
        self.assertEqual(after['shown']['text'], render(m, after))
        for text, meaning in [('1，改成2', 'yes'), ('如果家长登记就允许入园', 'yes'),
                              ('允许入园，不过得先登记', 'yes'), ('先不定，改成直接放行', 'defer')]:
            rep = respond(m, r, after, meaning, text)
            self.assertEqual((rep['status'], rep['left']), ('review', after['left']))

    def test_budget_still_records_deferral(self):
        m = ticket()
        r = attribute_explore.solve(m, Budget())
        d = start(m, r, Budget())
        reply = dict(answer_card(d), origin='user', meaning='defer', quote='先不定', why='明确暂缓')
        parked = continue_with(m, r, d, reply, Budget(work=1))
        self.assertEqual((parked['status'], parked['spent'], parked['shown']), ('unknown', 1, None))
        self.assertEqual(parked['deferred'], ['fact:ticket'])
        self.assertEqual(parked['history'][0]['quote'], '先不定')

    def model(self):
        m = equality()
        m['source'] += '上次没有原件。上次两份都没有。'
        m['case']['known'] = {'a': True}
        m['case']['quote'] = '原件'
        m['records'][0].update(quote='上次没有原件', known={'a': False})
        m['rules'] = []
        return m

    def test_irrelevant_receipt(self):
        m = self.model()
        m['case']['known']['b'] = True
        m['rules'] = [dict(id='first', when={'a': False}, then=True, quote='上次没有原件')]
        r = attribute_explore.solve(m, Budget(), width=1, branches=1)
        old = 'record:old:b'
        terms = dict(consult=[old], costs={'policy': 5, old: 1}, cost_basis='教学试算')
        d = start(m, r, Budget(), mode='greedy', terms=terms)
        self.assertEqual(d['plan']['uninformative'], [old])
        self.assertEqual(d['plan']['next'], 'policy')

    def test_smaller_set_avoids_check(self):
        m = self.model()
        m['records'].append(dict(id='prior', known=dict(a=False, b=False),
                                 quote='上次两份都没有', outcome=True))
        r = attribute_explore.solve(m, Budget(), width=1, branches=1)
        old = 'record:old:b'
        terms = dict(consult=[old], costs={'policy': 5, 'fact:b': 5, old: 1}, cost_basis='教学试算')
        d = start(m, r, Budget(), mode='greedy', terms=terms)
        self.assertIn('policy', d['plan']['unavailable'])
        self.assertEqual(d['plan']['next'], old)
        child = respond(m, r, d, 'yes', '有复印件', origin='record')
        self.assertEqual(child['plan']['next'], 'policy')
        self.assertNotIn('policy', child['plan']['unavailable'])

    def test_ambiguous_lookalike_checks(self):
        m = self.model()
        m['attributes'] = {k: ['合格', '不合格'] for k in ['a', 'b']}
        m['case']['known'] = {}
        r = attribute_explore.solve(m, Budget())
        with self.assertRaisesRegex(ValueError, '问法无法区分'):
            start(m, r, Budget())


if __name__ == '__main__':
    unittest.main()
