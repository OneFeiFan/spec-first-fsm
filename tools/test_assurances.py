"""Small adversarial games, dual coverage and counterfactual first actions."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from assurances import solve, validate, check_family, page
from contrast import read
from premises import Budget


def sample(name='edition'):
    return read(ROOT / 'assets' / 'assurances' / (name + '.json'))


def gains(result, which='solutions'):
    return [row['needs'] for row in result[which]]


def swap():
    return dict(source='成功。禁止出错。可以切换。', fields={'ok': '完成'},
                visible=[], start={'x': '未办', 'y': '已办'},
                goal=dict(test='$ok', quote='成功'), bad=dict(test=False, quote='禁止出错'),
                actions={'flip': dict(kind='base', say='切换', quote='切换')}, causes={},
                states={s: dict(values=dict(ok=s == 'y'),
                                moves=dict(flip=[dict(reply='已切换', to=t)]))
                        for s, t in [('x', 'y'), ('y', 'x')]})


class Guarantees(unittest.TestCase):
    def test_edition(self):
        m = sample()
        r = solve(m, Budget())
        self.assertEqual(gains(r), [['see:editionA']])
        self.assertEqual(r['information']['no_common_first_move'], [['first', 'second']])
        self.assertEqual(r['information']['first_with_perfect_information'],
                         dict(first=['a'], second=['b']))
        self.assertEqual(r['information']['insufficient_even_if_visible'], [])
        self.assertEqual(page(m, r).count('？'), 1)
        self.assertNotIn('应该', page(m, r))
        self.assertTrue(check_family(validate(m, Budget()), r, Budget()))

    def test_deliver(self):
        m = sample('deliver')
        r = solve(m, Budget())
        self.assertEqual(gains(r), [['enable:settle'], ['exclude:loss', 'see:delivered']])
        self.assertEqual(r['information']['insufficient_even_if_visible'], ['missing'])
        self.assertTrue(r['complete'] and r['checked'])
        self.assertNotIn('吗吗', page(m, r))
        self.assertEqual(page(m, r).count('？'), 1)
        self.assertFalse(r['adopted'] or r['frozen'])

    def test_mixed_goal_does_not_absorb(self):
        m = swap()
        r = solve(m, Budget())
        self.assertEqual(gains(r), [['see:ok']])
        n = r['trials'][r['base']]['nodes']
        self.assertEqual(n, [dict(states=['x', 'y'], responses={
            'flip': dict(reply='已切换', seen={}, to=0)})])
        self.assertFalse(r['information']['no_common_first_move'])
        m['private'] = ['ok']
        self.assertEqual(solve(m, Budget())['status'], 'insufficient')
        m['states']['x']['moves']['flip'][0]['reply'] = '从未办切到已办'
        r = solve(m, Budget())
        self.assertEqual(r['status'], 'sufficient')
        self.assertEqual(gains(r), [[]])
        self.assertEqual(r['trials'][r['base']]['nodes'][0]['rank'], 2)

    def test_empty_even_if_unreachable(self):
        m = sample('deliver')
        m['states']['twice']['moves']['settle'] = [dict(to='twice', reply='无响应', cause='loss')]
        r = solve(m, Budget())
        self.assertEqual(gains(r), [['enable:settle']])
        self.assertEqual(gains(r, 'discarded'), [['exclude:loss']])
        self.assertEqual(r['trials'][r['discarded'][0]['trial']]['emptied'],
                         dict(state='twice', action='settle'))
        self.assertTrue(r['complete'] and r['checked'])

    def test_all_invalid_no_vacuity(self):
        m = swap()
        m['private'] = ['ok']
        m['causes']['glitch'] = dict(say='错误', quote='出错')
        m['states']['x']['moves']['flip'][0]['cause'] = 'glitch'
        r = solve(m, Budget())
        self.assertEqual(gains(r, 'discarded'), [['exclude:glitch']])
        self.assertEqual(r['status'], 'insufficient')
        self.assertEqual(gains(r), [])

    def test_bad_beats_goal_and_known_stop(self):
        m = sample()
        m['start'] = {'aOK': '已经办好', 'badB': '打错'}
        r = solve(m, Budget())
        self.assertEqual(r['status'], 'insufficient')
        self.assertEqual(r['information']['insufficient_even_if_visible'], ['badB'])
        m['start'].pop('badB')
        r = solve(m, Budget())
        self.assertEqual(r['trials'][r['base']]['nodes'][0]['rank'], 0)
        self.assertEqual(r['status'], 'sufficient')

    def test_missing_proof_and_limits(self):
        m = sample('deliver')
        r = solve(m, Budget(), limit=1)
        self.assertEqual(r['status'], 'partial')
        self.assertFalse(r['complete'])
        self.assertTrue(r['checked'])
        self.assertEqual(len(gains(r)), 1)
        c = validate(m, Budget())
        bogus = deepcopy(r)
        bogus.update(complete=True, status='alternatives')
        with self.assertRaisesRegex(ValueError, '尚缺'):
            check_family(c, bogus, Budget())
        del r['solutions'][0]['without']['enable:settle']
        with self.assertRaisesRegex(ValueError, '极小项'):
            check_family(c, r, Budget())
        self.assertEqual(solve(m, Budget(), cap=1)['status'], 'unknown')
        self.assertEqual(solve(m, Budget(work=1))['status'], 'unknown')

    def test_uncertain_source_and_missing_branch(self):
        m = sample()
        del m['states']['first']['moves']['a']
        with self.assertRaisesRegex(ValueError, '动作'):
            solve(m, Budget())
        m = sample()
        m['source'] = m['source'].replace('印甲版，', '印甲版？')
        with self.assertRaisesRegex(ValueError, '未定'):
            solve(m, Budget())

    def test_independent_fixed_point(self):
        # All maps with one hidden Boolean, a single command, a shared or
        # distinct reply, and goal y. At most 3 nonempty beliefs can occur.
        for left, right, distinct in product(('x', 'y', 'xy'), ('x', 'y', 'xy'), [False, True]):
            model = swap()
            funcs = dict(x=left, y=right)
            for s, targets in funcs.items():
                model['states'][s]['moves']['flip'] = [
                    dict(to=t, reply=s if distinct else 'done') for t in targets]
            check = solve(model, Budget())
            self.assertTrue(check['complete'] and check['checked'])
            guaranteed = set()
            for visible in (False, True):
                # Count the smallest horizon at which every initial observation wins.
                good = {frozenset('y')}
                for _ in range(3):
                    before = good.copy()
                    for group in ('x', 'xy'):
                        blocks = {}
                        for s in group:
                            for t in funcs[s]:
                                blocks.setdefault((s if distinct else '', t if visible else ''), set()).add(t)
                        if all(frozenset(k) in before for k in blocks.values()):
                            good.add(frozenset(group))
                if frozenset('x' if visible else 'xy') in good:
                    guaranteed.add(visible)
            expected = [[]] if False in guaranteed else [['see:ok']] if guaranteed else []
            self.assertEqual(gains(check), expected, (left, right, distinct))


if __name__ == '__main__':
    unittest.main()
