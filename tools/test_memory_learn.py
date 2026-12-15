"""Tiny finite-language oracles and regression tests for additional memory."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
import memory_learn
from memory_evidence import histories
from memory_behavior import audit, canonical, replay
from premises import Budget


def make(samples, alphabet='at'):
    return dict(source='授权规则。' + '。'.join(alphabet) + '。记录在册。',
                facts=dict(dummy='标记'), initial=[],
                actions={k: dict(anchor=k, text=k, set=[], clear=[], test=[], fixed=k != 't')
                         for k in alphabet},
                examples=[dict(id=f'eg{i}', trace=list(word), quote='记录在册', allow=mark != '-',
                               status='assumed' if mark == '?' else 'given')
                          for i, (word, mark) in enumerate(samples)])


def solve(m, **kw):
    return memory_learn.solve(m, Budget(), **kw)


def signature(word, transient, redeem, permissions):
    q = 0
    result = []
    for a in word:
        ok = a == 'a' or permissions[q]
        result.append(ok)
        if ok:
            q = (transient if a == 'a' else redeem)[q]
    return tuple(result)


def independent(k, observations, probes):
    """Exhaust all raw tables, including redundant and unreachable encodings."""
    possible = set()
    for table in product(range(k), repeat=k * 2):
        for enabled in product([False, True], repeat=k):
            def read(word):
                return signature(word, table[:k], table[k:], enabled)

            if all(read(word) == (True,) * (len(word) - 1) + (sign == '+',)
                   for word, sign in observations):
                possible.add(tuple(read(word) for word in probes))
    return possible


class Memory(unittest.TestCase):
    def test_prestate_not_written_value(self):
        m = make([('t', '-'), ('at', '-'), ('abt', '+')], 'abt')
        m['actions']['a']['set'] = ['dummy']
        m['actions']['b']['clear'] = ['dummy']
        # Only b can use the old flag in this particular certificate.
        machine = dict(size=2, features=[], target='t', update_fields=['dummy'],
                       allow={'': [False, True]}, delta={
                           'a': {'0': [0, 0], '1': [0, 0]},
                           'b': {'0': [0, 0], '1': [1, 1]},
                           't': {'0': [0, 0], '1': [0, 0]}})
        self.assertTrue(audit(m, machine, Budget())['fits_assumed'])
        self.assertTrue(replay(m, machine, ['a','b','t'], Budget())[-1]['allow'])
        self.assertFalse(replay(m, machine, ['b','t'], Budget())[-1]['allow'])
        del machine['delta']['b']['1']
        with self.assertRaisesRegex(ValueError, '操作前'):
            canonical(m, machine, Budget())
        with self.assertRaisesRegex(ValueError, '更新记忆'):
            solve(m, updates=['unlisted'])

    def test_full_conditional_enumeration(self):
        m = make([('t', '-'), ('at', '+')])
        m['actions']['a']['set'] = ['dummy']
        r = solve(m, updates=['dummy'], enumerate_limit=16)
        self.assertTrue(r['enumeration']['complete'])
        self.assertEqual(r['minimum'], 2)
        # With a constant true field after A there remain two choices
        # for each of A(0), A(1) and T(1). A(0) can now depend on whether
        # the rule has previously been activated.
        vocab = set()
        for a0, a1, t1 in product([0, 1], repeat=3):
            probes = []
            for n in range(1, 6):
                for word in product('at', repeat=n):
                    q, flag, responses = 0, 0, []
                    for op in word:
                        responses.append(op == 'a' or q == 1)
                        if op == 'a':
                            q = (a0, a1)[q] if flag else 1
                            flag = 1
                        elif q:
                            q = t1
                    probes.append(tuple(responses))
            vocab.add(tuple(probes))
        self.assertEqual(len(vocab), r['behavior_count'])
        self.assertTrue(all(x['machine']['update_fields'] == ['dummy'] for x in r['behaviors'].values()))
    def test_names_and_unavailable_memory(self):
        m = make([('t', '-')], 'abt')
        m['actions']['a']['text'] = m['actions']['b']['text'] = '处理'
        m['actions']['a']['set'] = ['dummy']
        m['actions']['t']['test'] = ['dummy']
        r = solve(m)
        self.assertIn('处理（a）', memory_learn.page(m, r))
        self.assertIn('成功时只按', memory_learn.explanation(m, r))
        m['examples'].append(dict(id='more', quote='记录在册', status='given', trace=['a', 't'], allow=True))
        m['actions']['t']['test'] = []
        more = solve(m, maximum=1)
        self.assertEqual(more['history']['other_fields']['minimum'], [['dummy']])
        self.assertIn('“标记”', memory_learn.explanation(m, more))

    def test_direct_table_oracle(self):
        data = [('t', '-'), ('at', '+')]
        probes = [seq for n in range(1, 5) for seq in product('at', repeat=n)]
        self.assertFalse(independent(1, data, probes))
        correct = independent(2, data, probes)
        r = solve(make(data), enumerate_limit=8)
        self.assertEqual(r['minimum'], 2)
        self.assertTrue(r['enumeration']['complete'])
        observed = set()
        for item in r['behaviors'].values():
            m = item['machine']
            observed.add(tuple(signature(w, m['delta']['a'], m['delta']['t'], m['allow']['']) for w in probes))
        self.assertEqual(observed, correct)
        self.assertEqual(r['behavior_count'], 4)
        j = probes.index(tuple(r['question']['steps']))
        self.assertEqual(len({v[j] for v in correct}), 2)
        self.assertEqual(len(probes[j]), min(len(p) for i, p in enumerate(probes)
                                            if len({v[i] for v in correct}) == 2))
        self.assertEqual(r['frontier']['compared_through'], len(probes[j]) - 1)

    def test_implicit_success_conflict(self):
        data = [('at', '-'), ('ata', '+')]
        r = solve(make(data))
        self.assertEqual(r['status'], 'revise')
        self.assertEqual(r['history']['issues'][0]['observations'], [0, 1])
        self.assertEqual(r['proof']['calls'], 0)
        r = solve(make([('at', '-'), ('ata', '?')]))
        self.assertEqual(r['minimum'], 1)
        self.assertEqual(r['status'], 'same')
        self.assertEqual(r['behaviors'][r['reference']]['check']['contrary_assumptions'], ['eg1'])

    def test_order_beats_last_or_count(self):
        m = make([('t', '-'), ('at', '-'), ('bt', '-'), ('abct', '+'), ('bact', '-')], 'abct')
        r = solve(m, maximum=4)
        self.assertEqual(r['minimum'], 3)
        self.assertEqual(r['history']['separation']['lower'], 2)
        self.assertEqual(r['unsat_sizes'], [2])
        self.assertTrue(r['complete'])
        self.assertFalse(r['enumeration']['complete'])
        self.assertFalse(r['history']['other_fields']['possible'])
        self.assertTrue(r['question'])

    def test_denied_action_cannot_change_memory(self):
        r = solve(make([('t', '+'), ('tt', '-')], 't'))
        self.assertEqual(r['minimum'], 2)
        self.assertEqual((r['status'], r['behavior_count']), ('same', 1))
        self.assertEqual(r['frontier']['compared_through'], 2)

    def test_minimality_is_not_truth(self):
        m = make([('t', '-')])
        basic = solve(m)
        larger = solve(m, extra=1)
        self.assertEqual((basic['status'], basic['minimum']), ('same', 1))
        self.assertEqual((larger['minimum'], larger['examined_size']), (1, 2))
        self.assertEqual(larger['question']['steps'], ['a', 't'])

    def test_already_available_field_or_hard_guard(self):
        m = make([('t', '-'), ('at', '+')])
        m['actions']['a']['set'] = ['dummy']
        r = solve(m)
        self.assertEqual(r['minimum'], 2)
        self.assertEqual(r['history']['other_fields']['minimum'], [['dummy']])
        m['actions']['t']['requires'] = ['dummy']
        g = solve(m)
        self.assertEqual(g['minimum'], 1)
        self.assertEqual(g['status'], 'same')
        self.assertEqual(g['history']['skipped'][0]['id'], 'eg0')

    def test_bounds_and_partial_enumeration(self):
        m = make([('t', '-'), ('at', '-'), ('aat', '-'), ('aaat', '+')])
        smaller = solve(m, maximum=3)
        self.assertEqual(smaller['status'], 'larger')
        self.assertEqual(smaller['history']['separation']['lower'], 4)
        self.assertEqual(smaller['proof']['calls'], 0)
        short = solve(m, depth=3)
        self.assertEqual(short['minimum'], 4)
        self.assertEqual((short['status'], short['question']), ('unknown', None))
        partial = solve(m, enumerate_limit=1)
        self.assertEqual(partial['status'], 'ask')
        self.assertFalse(partial['enumeration']['complete'])
        self.assertNotIn('behavior_count', partial)
        self.assertEqual(len(partial['question']['steps']), 5)
        self.assertFalse(partial['adopted'] or partial['frozen'])

    def test_fixed_event_does_not_create_fake_need(self):
        m = make([('t', '+'), ('a', '-')])
        r = histories(m, Budget())
        self.assertEqual(r['issues'][0]['action'], 'a')
        self.assertEqual(len(r['observations']), 1)


if __name__ == '__main__':
    unittest.main()
