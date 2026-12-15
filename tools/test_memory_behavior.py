"""Tiny, hand-derived finite memory examples. No solver or application."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from learn_rules import target_of
from memory_behavior import audit, canonical, distinguish, replay
from premises import Budget, Limit


def sample(name, steps, allow, status='given'):
    return dict(id=name, quote='试验记录', trace=steps, allow=allow, status=status)


class Replay(unittest.TestCase):
    def setUp(self):
        self.m = dict(
            source='试验记录。标记、等待、取走。', facts=dict(ready='已标记', done='已取走'), initial=[],
            actions=dict(
                tag=dict(text='标记', anchor='标记', fixed=True, requires=['!ready'], set=['ready'], clear=['done']),
                wait=dict(text='等待', anchor='等待', fixed=True, set=[], clear=[]),
                take=dict(text='取走', anchor='取走', requires=['ready', '!done'], set=['done'], clear=['ready'])),
            examples=[sample('initial', ['take'], False), sample('fixed', ['tag', 'tag'], False),
                      sample('denied', ['tag', 'take'], False), sample('ok', ['tag', 'wait', 'take'], True)])
        self.h = dict(size=2, target=target_of(self.m, Budget()), features=['done', 'ready'],
                      delta=dict(tag=[1, 0], wait=[1, 0], take=[1, 0]), allow={'01': [True, False]})

    def test_hard_guards_and_denials_do_not_advance(self):
        steps = ['take', 'tag', 'tag', 'take', 'wait', 'take', 'take', 'tag']
        expected = [(False, [], 0), (True, ['ready'], 1), (False, ['ready'], 1), (False, ['ready'], 1),
                    (True, ['ready'], 0), (True, ['done'], 1), (False, ['done'], 1), (True, ['ready'], 0)]
        self.assertEqual(replay(self.m, self.h, steps, Budget()),
                         [dict(action=a, allow=ok, after=s, memory=i) for a, (ok, s, i) in zip(steps, expected)])
        self.assertEqual(replay(self.m, self.h, [], Budget()), [])
        with self.assertRaises(ValueError):
            replay(self.m, self.h, ['unknown'], Budget())

    def test_assumptions_and_required_prefixes(self):
        self.assertEqual(audit(self.m, self.h, Budget()), dict(fits_assumed=True, contrary_assumptions=[]))
        self.m['examples'].extend([
            sample('prefix', ['tag', 'take', 'take'], False, 'assumed'),
            sample('hard', ['tag', 'tag'], True, 'assumed'),
            sample('agrees', ['tag', 'take'], False, 'assumed'),
            sample('last', ['tag', 'wait', 'take'], False, 'assumed')])
        self.assertEqual(audit(self.m, self.h, Budget()),
                         dict(fits_assumed=False, contrary_assumptions=['prefix', 'hard', 'last']))
        for i in (4, 5, 7):
            with self.subTest(i=i), self.assertRaises(ValueError):
                examples = [dict(e, status='given') if j == i else e for j, e in enumerate(self.m['examples'])]
                audit(dict(self.m, examples=examples), self.h, Budget())

    def test_invalid_machines(self):
        h = self.h
        for bad in [dict(size=True), dict(size=0), dict(target='wait'), dict(features=['ready', 'done']),
                    dict(features=['done']), dict(delta={}), dict(delta=dict(h['delta'], tag=[0])),
                    dict(delta=dict(h['delta'], take=[False, 1])), dict(delta=dict(h['delta'], wait=[0, 2])),
                    dict(allow={'01': [1, False]}), dict(allow={'01': [True]}), dict(allow={}),
                    dict(allow={**h['allow'], '0x': [True, True]})]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                audit(self.m, dict(h, **bad), Budget())

    def test_only_reachable_rows_required(self):
        # An unobserved but reachable context must still have a defined outcome.
        model = dict(self.m, examples=self.m['examples'][:1])
        with self.assertRaises(ValueError):
            canonical(model, dict(self.h, allow={}), Budget())
        # If only a successful target could create 'done', its denial hides that row.
        model['actions']['take']['requires'] = []
        denied = dict(self.h, allow={'00': [False, False], '01': [False, False]})
        extra = dict(denied, allow={**denied['allow'], '10': [True, True]})
        self.assertEqual(canonical(model, denied, Budget()), canonical(model, extra, Budget()))
        self.assertIsNone(distinguish(model, denied, extra, Budget()))

    def test_same_memory_pair_different_visible_facts(self):
        # 'ready' gates the target even though the target observes only 'done'.
        self.m['actions']['take']['test'] = ['done']
        self.m['examples'] = self.m['examples'][:2]
        h = dict(size=1, target=target_of(self.m, Budget()), features=['done'],
                 delta=dict(tag=[0], wait=[0], take=[0]), allow={'0': [True]})
        other = dict(h, allow={'0': [False]})
        result = distinguish(self.m, h, other, Budget())
        self.assertEqual(result['steps'], ['tag', 'take'])
        self.assertEqual(result['left'][-1]['after'], ['done'])
        self.assertEqual(result['right'][-1]['after'], ['ready'])
        self.assertNotEqual(canonical(self.m, h, Budget()), canonical(self.m, other, Budget()))


def cycle(*answers):
    k = len(answers)
    return dict(size=k, target='probe', features=[], allow={'': list(answers)},
                delta=dict(tick=[*range(1, k), 0], probe=list(range(k))))


class Equivalence(unittest.TestCase):
    def setUp(self):
        self.m = dict(source='试验记录。计数、检查。', facts=dict(seen='已计数'), initial=[],
                      actions=dict(tick=dict(text='计数', anchor='计数', fixed=True, set=['seen'], clear=[]),
                                   probe=dict(text='检查', anchor='检查', set=[], clear=[], test=[])),
                      examples=[sample('first', ['probe'], True)])
        target_of(self.m, Budget())

    def test_merge_visible_and_hidden_duplicates(self):
        # Quotienting must merge even the first even state (where seen was false).
        parity = cycle(True, False)
        duplicate = cycle(True, False, True, False)
        extra = dict(size=3, target='probe', features=[], allow={'': [True, True, False]},
                     delta=dict(tick=[2, 1, 0], probe=[0, 2, 1]))
        for h in [parity, duplicate, extra]:
            self.assertEqual(canonical(self.m, h, Budget()),
                             dict(actions=['probe', 'tick'], rows=[[0, 1], [None, 0]]))
            self.assertIsNone(distinguish(self.m, parity, h, Budget()))

    def test_delayed_disagreement(self):
        # Probes do not change the clocks. Ticks 0..4 give T,T,F,T,T on both.
        # Tick 5 gives F on the three-cycle and T on the four-cycle.
        a, b = cycle(True, True, False), cycle(True, True, False, True)
        self.assertNotEqual(canonical(self.m, a, Budget()), canonical(self.m, b, Budget()))
        result = distinguish(self.m, a, b, Budget())
        steps = ['tick'] * 5 + ['probe']
        self.assertEqual(result['steps'], steps)
        for key, period, ok in [('left', 3, False), ('right', 4, True)]:
            expected = [dict(action='tick', memory=n % period, allow=True, after=['seen']) for n in range(1, 6)]
            expected.append(dict(action='probe', memory=5 % period, allow=ok, after=['seen']))
            self.assertEqual(result[key], expected)

    def test_successful_target_can_be_part_of_prefix(self):
        a, b = cycle(True, False), cycle(True, False)
        b['delta']['probe'] = [1, 1]
        self.assertEqual(distinguish(self.m, a, b, Budget())['steps'], ['probe', 'probe'])
        self.assertEqual(distinguish(self.m, a, cycle(False), Budget())['steps'], ['probe'])

    def test_exhaustion_is_not_equivalence(self):
        h = cycle(True, False)
        for fn, args in [(replay, (h, [])), (audit, (h,)), (canonical, (h,)), (distinguish, (h, h))]:
            with self.subTest(fn=fn), self.assertRaises(Limit):
                fn(self.m, *args, Budget(work=0))


if __name__ == '__main__':
    unittest.main(verbosity=2)
