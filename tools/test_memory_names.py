"""Small machines with independently specified histories and decisions."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from learn_rules import target_of
from memory_names import names
from premises import Budget, Limit


def example(allow, **transitions):
    size = len(allow)
    labels = dict(send='提交', undo='撤回', apply='办理')
    actions = {a: dict(text=text, anchor=text, set=[], clear=[], fixed=a != 'apply')
               for a, text in labels.items()}
    actions['apply']['test'] = []
    quote = '可以办理' if allow[0] else '不能办理'
    m = dict(source='提交、撤回。起初' + quote + '。', facts=dict(ticket='有票'), initial=[],
             actions=actions, examples=[dict(id='start', quote=quote, trace=['apply'],
                                             allow=allow[0], status='given')])
    machine = dict(target=target_of(m, Budget()), size=size, features=[], allow={'': allow},
                   delta={a: transitions.get(a, list(range(size))) for a in actions})
    return m, machine


class Readings(unittest.TestCase):
    def test_common_histories(self):
        # The only supplied observation is a decision at the opening.
        for decisions, delta, kind, params in [
            ([False, False, True], dict(send=[1, 2, 2]), 'count', dict(n=2)),
            ([False, True], dict(send=[1, 1], undo=[0, 0], apply=[0, 0]), 'last', {}),
            ([False, True], dict(send=[1, 1], undo=[0, 0]), 'since', dict(reset='undo')),
            ([False, False, True], dict(send=[1, 1, 2], undo=[0, 2, 2]), 'ordered', dict(then='undo')),
            ([False, False, True], dict(send=[1, 2, 2], undo=[0, 0, 0]), 'reset_count',
             dict(n=2, reset='undo')),
            ([False, True, False], dict(send=[1, 2, 0]), 'modulo', dict(period=3, remainder=1)),
        ]:
            with self.subTest(kind=kind):
                m, machine = example(decisions, **delta)
                reading, = names(m, machine, Budget())
                expected = dict(kind=kind, event='send', negated=False, **params)
                self.assertEqual({k: reading[k] for k in expected}, expected)
                self.assertIn('提交', reading['say'])
                self.assertIn('办理', reading['say'])
                self.assertGreaterEqual(reading['product_states'], machine['size'])

    def test_cycle_disproves_seen_once(self):
        # The first submission agrees with "ever", the second returns to
        # machine state 0 with a *different* history state for that template.
        m, machine = example([True, False], send=[1, 0])
        reading, = names(m, machine, Budget())
        self.assertEqual((reading['kind'], reading['period'], reading['negated']), ('modulo', 2, True))
        self.assertIn('偶数（含 0 次）', reading['say'])

    def test_ambiguous_labels_and_upper_bound(self):
        m, machine = example([True, True, False], send=[1, 2, 2])
        m['actions']['undo']['text'] = '提交'
        m['facts']['voucher'] = '有票'
        m['actions']['apply']['requires'] = ['!voucher']
        reading, = names(m, machine, Budget())
        self.assertIn('“提交”（send）累计成功不足 2 次', reading['say'])
        self.assertIn('“有票”（voucher）不成立', reading['say'])

    def test_field_and_hard_guards(self):
        for join in ('and', 'or'):
            for positive in (False, True):
                with self.subTest(join=join, positive=positive):
                    opening = join == 'or' and not positive
                    m, machine = example([opening, True], send=[1, 1])
                    m['facts'].update(blocked='已锁定', hidden='隐藏标记')
                    m['actions']['apply'].update(test=['ticket', 'hidden'], requires=['!blocked'])
                    m['actions']['undo']['set'] = ['ticket']
                    m['actions']['lock'] = dict(text='锁定', anchor='办理', set=['blocked', 'hidden'],
                                                clear=[], fixed=True)
                    machine['delta']['lock'] = [0, 0]
                    machine['features'] = ['hidden', 'ticket']
                    # No rows for hidden=1, which is only reachable behind the hard guard.
                    machine['allow'] = {}
                    for ticket in (False, True):
                        lit = ticket == positive
                        machine['allow']['01' if ticket else '00'] = [
                            (lit or old) if join == 'or' else (lit and old) for old in (False, True)]
                    self.assertEqual(m['examples'][0]['allow'], machine['allow']['00'][0])
                    reading = names(m, machine, Budget(), limit=1)[0]
                    self.assertEqual((reading['kind'], reading['join'], reading['literal']),
                                     ('count', join, 'ticket' if positive else '!ticket'))
                    self.assertIn('“已锁定”不成立', reading['say'])

    def test_rejection_closes_path_and_keeps_multiple_readings(self):
        # A second successful application is unreachable. No previous success
        # and even parity are equivalent here, despite differing on two successes.
        m, machine = example([True, False], apply=[1, 1])
        readings = names(m, machine, Budget())
        self.assertEqual({r['kind'] for r in readings}, {'count', 'modulo'})
        self.assertIn('还未成功过', readings[0]['say'])
        self.assertEqual(names(m, machine, Budget(), limit=1), readings[:1])
        self.assertEqual(names(m, machine, Budget(), limit=0), [])

    def test_no_template_or_no_observable_split(self):
        # Combined parity of two actions is outside this one-event modulo language.
        m, machine = example([False, True], send=[1, 0], undo=[1, 0])
        self.assertEqual(names(m, machine, Budget()), [])
        m['actions']['send']['requires'] = ['ticket']
        m['actions']['undo']['requires'] = ['ticket']
        self.assertEqual(names(m, machine, Budget()), [])

    def test_insufficient_budget(self):
        m, machine = example([False, False, True], send=[1, 2, 2])
        with self.assertRaises(Limit):
            names(m, machine, Budget(work=15))


if __name__ == '__main__':
    unittest.main(verbosity=2)
