"""Hand-built certificates and targeted corruptions, independent of the solver."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from assurance_audit import audit
from premises import Budget, Limit


def model():
    def state(done, flag, bad=False, mark=False):
        return dict(values=dict(done=done, flag=flag, bad=bad, mark=mark),
                    moves=dict(step=None, local=None, retry=None))

    states = dict(a=state(False, False), b=state(True, False), c=state(True, True),
                  d=state(True, True, mark=True), z=state(True, True, bad=True))
    for s, t in [('a', 'c'), ('b', 'd')]:
        states[s]['moves']['step'] = [dict(to=t, reply='ok'), dict(to='b', reply='ok' if s == 'a' else 'next'),
                                      dict(to=s, reply='wait', cause='late')]
        states[s]['moves']['retry'] = [dict(to='z' if s == 'a' else 'c', reply='halt')]
    states['a']['moves']['local'] = [dict(to='b', reply='ok')]
    return dict(fields={k: k for k in states['a']['values']}, visible=['flag'], private=['bad'],
                start=dict(a='a', b='b', c='c'), goal=dict(test=['and', '$done', True]),
                bad=dict(test='$bad'), states=states, causes=dict(late={}),
                actions=dict(step=dict(kind='base'), local=dict(kind='base'), retry=dict(kind='proposal')))


def edge(reply, flag, to, **seen):
    return dict(reply=reply, seen=dict(flag=flag, **seen), to=to)


def stop(*states):
    return dict(states=list(states), act=None, rank=0, results=[])


def win():
    root = dict(states=['a', 'b'], act='step', rank=1,
                results=[edge('ok', True, 2), edge('ok', False, 3), edge('next', False, 3)])
    return dict(status='win', gains=['exclude:late'], roots=[1, 0],
                nodes=[root, stop('c'), stop('c', 'd'), stop('b')])


def lose():
    root = dict(states=['a', 'b'], responses=dict(step=edge('wait', False, 0), retry=edge('halt', True, 1)))
    return dict(status='lose', gains=['enable:retry'], roots=[0],
                nodes=[root, dict(states=['c', 'z'], responses={})])


class AssuranceAudit(unittest.TestCase):
    def reject_changes(self, m, trial, changes):
        for path, value in changes:
            with self.subTest(path=path, value=value):
                changed = deepcopy(trial)
                current = changed
                for key in path[:-1]:
                    current = current[key]
                current[path[-1]] = value
                with self.assertRaises(ValueError):
                    audit(m, changed, Budget())

    def test_win_groups_and_rank(self):
        m, t = model(), win()
        self.assertIs(audit(m, t, Budget()), True)
        root = ('nodes', 0)
        results = t['nodes'][0]['results']
        self.reject_changes(m, t, [
            (('roots',), [0]), (('roots',), [0, 1, 1]), (('roots',), [0, 2]),
            (root + ('states',), ['a']), (root + ('act',), 'local'), (root + ('act',), 'retry'),
            (root + ('rank',), 2), (root + ('results',), results[1:]),
            (root + ('results', 0, 'to'), 1), (root + ('results', 2), results[1]),
            (root + ('results', 0, 'reply'), 'later'), (root + ('results', 0, 'seen'), {}),
            (root + ('results', 0, 'seen'), dict(flag=True, mark=False)),
            (('nodes', 1, 'act'), 'step'), (('nodes', 1, 'rank'), 1),
            (('nodes', 1, 'results'), results), (('nodes', 2, 'states'), ['d']),
            (('nodes',), t['nodes'] + [stop('b')]), (('nodes',), t['nodes'] + [stop('d')]),
            (('gains',), []),
        ])
        # A non-decreasing cycle still fails with every observation listed.
        t['gains'] = []
        results.append(edge('wait', False, 0))
        with self.assertRaises(ValueError):
            audit(m, t, Budget())

    def test_longest_branch_and_mixed_goals(self):
        m, t = model(), win()
        m['states']['d']['values']['done'] = False
        for s in 'cd':
            m['states'][s]['moves']['step'] = [dict(to='b', reply='again')]
        t['nodes'][2].update(rank=1, act='step', results=[edge('again', False, 3)])
        t['nodes'][0]['rank'] = 2
        self.assertIs(audit(m, t, Budget()), True)
        self.reject_changes(m, t, [(('nodes', 0, 'rank'), 1)])
        # The original one-step policy now stops with d still unfinished.
        with self.assertRaises(ValueError):
            audit(m, win(), Budget())
        m['states']['c']['values']['bad'] = True
        with self.assertRaises(ValueError):
            audit(m, t, Budget())

    def test_new_observation_at_start_and_after_move(self):
        m, t = model(), win()
        t['gains'].append('see:done')
        t['roots'].append(2)
        t['nodes'][0].update(states=['a'], results=[edge('ok', True, 1, done=True),
                                                   edge('ok', False, 2, done=True)])
        t['nodes'].pop(2)
        self.assertIs(audit(m, t, Budget()), True)
        self.reject_changes(m, t, [(('roots',), [0, 1]), (('nodes', 0, 'states'), ['a', 'b']),
                                   (('nodes', 0, 'results', 0, 'seen'), dict(flag=True))])

    def test_new_field_splits_identical_replies(self):
        m, t = model(), win()
        t['gains'].append('see:mark')
        t['nodes'][2] = stop('d')
        results = [edge('ok', True, 1, mark=False), edge('ok', True, 2, mark=True),
                   edge('ok', False, 3, mark=False), edge('next', False, 3, mark=False)]
        t['nodes'][0]['results'] = results
        self.assertIs(audit(m, t, Budget()), True)
        self.reject_changes(m, t, [(('nodes', 0, 'results'), results[1:]),
                                   (('nodes', 0, 'results', 0, 'to'), True),
                                   (('nodes', 0, 'results', 1, 'seen', 'mark'), False)])

    def test_losing_loop_and_hazard_overrides_goal(self):
        m, t = model(), lose()
        self.assertIs(audit(m, t, Budget()), True)
        responses = ('nodes', 0, 'responses')
        step = edge('wait', False, 0)
        self.reject_changes(m, t, [
            (('roots',), []), (('roots',), [0, 1]), (('nodes', 0, 'states'), ['a']),
            (('gains',), []), (('gains',), ['enable:retry', 'exclude:late']),
            (responses, dict(step=step)), (responses + ('local',), step),
            (responses + ('step', 'reply'), 'ok'), (responses + ('retry', 'to'), 0),
            (('nodes', 1, 'states'), ['z']), (('nodes', 1, 'responses'), dict(step=step)),
        ])
        m['states']['z']['values']['bad'] = False
        with self.assertRaises(ValueError):
            audit(m, t, Budget())

    def test_no_uniform_action(self):
        m = model()
        m['states']['b']['moves']['step'] = None
        t = dict(status='lose', gains=[], roots=[0], nodes=[dict(states=['a', 'b'], responses={})])
        self.assertIs(audit(m, t, Budget()), True)
        self.reject_changes(m, t, [(('nodes', 0, 'states'), ['c']), (('gains',), ['enable:retry'])])

    def test_invalid_even_for_unreachable_disabled_proposal(self):
        m = model()
        m['start'] = dict(c='c')
        m['states']['d']['moves']['retry'] = [dict(to='b', reply='wait', cause='late')]
        t = dict(status='invalid', gains=['exclude:late'], emptied=dict(state='d', action='retry'))
        self.assertIs(audit(m, t, Budget()), True)
        self.reject_changes(m, t, [(('gains',), []), (('nodes',), []), (('emptied', 'state'), 'z'),
                                   (('emptied',), dict(state='a', action='step')),
                                   (('emptied', 'action'), []), (('emptied', 'bogus'), True)])
        with self.assertRaises(ValueError):
            audit(m, dict(status='win', gains=t['gains'], roots=[0], nodes=[stop('c')]), Budget())

    def test_types_unknown_options_and_budget(self):
        m, t = model(), win()
        result = ('nodes', 0, 'results', 0)
        self.reject_changes(m, t, [
            (('status',), []), (('extra',), 1), (('roots',), [True, 0]), (('roots',), [-3, 0]),
            (('nodes', 0, 'rank'), True), (('nodes', 1, 'rank'), 0.0), (('nodes', 0, 'act'), []),
            (('nodes', 0, 'states'), ['b', 'a']), (('nodes', 0, 'states'), ['a', 'a', 'b']),
            (('nodes', 0, 'states'), [dict()]), (('nodes', 0, 'states'), ['a', 'unknown']),
            (result + ('to',), 42), (result + ('to',), False), (result + ('seen', 'flag'), 1),
            (result + ('extra',), 0), (result + ('reply',), []),
            (('gains',), ['exclude:late', 'see:bad']), (('gains',), ['exclude:late', 'see:flag']),
            (('gains',), ['enable:step', 'exclude:late']), (('gains',), ['exclude:late', 'exclude:late']),
            (('gains',), ['exclude:late', 'enable:retry']), (('gains',), ['exclude:late', 'exclude:none']),
        ])
        with self.assertRaises(Limit):
            audit(m, t, Budget(work=4))


if __name__ == '__main__':
    unittest.main(verbosity=2)
