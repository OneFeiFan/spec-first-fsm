"""Tiny two-state interviews. A fixed sign-in can reset, preserve or flip eligibility."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'spec-first-fsm' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from contrast import read
from interview import answer_card, continue_with, render, reword, start
from memory_behavior import replay
from memory_learn import solve
from premises import Budget, Limit
from question_sources import scene, translate
from scoped_rules import load_report
from spec_only import digest


def sample():
    return dict(source='首次刷卡能进。紧接着再刷不通过。签到后刷卡待定。', facts=dict(flag='已签到'), initial=[],
                actions=dict(t=dict(text='刷卡入场', anchor='刷卡', set=[], clear=[], test=[]),
                             r=dict(text='签到', anchor='签到', set=[], clear=[], fixed=True)),
                examples=[dict(id='first', trace=['t'], quote='首次刷卡能进', allow=True, status='given'),
                          dict(id='second', trace=list('tt'), quote='紧接着再刷不通过', allow=False,
                               status='given'),
                          dict(id='guess', trace=list('rt'), quote='签到后刷卡待定', allow=False,
                               status='assumed')])


class MemoryInterview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = sample()
        cls.r = solve(cls.m, Budget(), enumerate_limit=16, explain=False)
        cls.first = start(cls.m, cls.r, Budget())

    def respond(self, prev, meaning, quote, **changes):
        reply = dict(answer_card(prev), meaning=meaning, quote=quote, origin='exercise', why='演练')
        reply.update(changes)
        return continue_with(self.m, self.r, prev, reply, Budget())

    def test_joint_domains_and_shortest_alias(self):
        d = self.first
        self.assertEqual((len(d['left']), d['plan']['worst_cost']), (4, 2))
        self.assertEqual(d['shown']['prompt']['steps'], list('rt'))
        self.assertEqual(render(self.m, d).count('？'), 1)
        self.assertNotIn('记忆', render(self.m, d))
        work = d['work']
        by_steps = {''.join(item['steps']): q for q, item in work['scenes'].items()}
        self.assertNotIn('rrrt', by_steps)
        partial = by_steps['rtrt']
        self.assertIn(partial, d['plan']['unavailable'])
        with self.assertRaisesRegex(ValueError, '剩余范围'):
            scene(self.m, self.r, work, d['left'], partial, Budget())
        seen = set()
        for q, row in work['model']['questions'].items():
            steps = work['scenes'][q]['steps']
            vector = tuple(row['replies'][k][0] for k in d['left'])
            self.assertNotIn(vector, seen)
            seen.add(vector)
            domain = []
            for k, value in zip(d['left'], vector):
                trace = replay(self.m, self.r['behaviors'][k]['machine'], steps, Budget())
                if all(t['allow'] for t in trace[:-1]):
                    domain.append(k)
                    self.assertEqual(value, 'yes' if trace[-1]['allow'] else 'no')
                else:
                    self.assertEqual(value, 'outside')
            self.assertEqual(row['domains'], [domain])
        left = work['model']['questions'][partial]['domains'][0]
        pair = scene(self.m, self.r, work, left, partial, Budget())['witnesses']
        self.assertTrue(pair['yes']['trace'][-1]['allow'])
        self.assertFalse(pair['no']['trace'][-1]['allow'])

    def test_exact_paths_and_answer_binding(self):
        p, d = self.first['shown']['prompt'], self.first
        new = reword(d, dict(previous=d['seal'], question=p['id'], situation='只签过一次到。',
                             ask='此时刷卡能进吗？', yes=p['yes'], no=p['no'], why='简洁'))
        for effect, text, kw in [('yes', '2', {}), ('yes', '1', dict(shown=d['shown']['text'])),
                                 ('yes', '1', dict(origin='record')), ('revise', '我说错了', {})]:
            result = self.respond(new, effect, text, **kw)
            self.assertEqual((result['status'], result['left']), ('review', d['left']))
        leaves = set()
        for answer, text in [('yes', '1'), ('no', '2')]:
            nxt = self.respond(new, answer, text)
            self.assertEqual((len(nxt['left']), nxt['status'], nxt['spent']), (2, 'ask', 1))
            for value, digit in [('yes', '1'), ('no', '2')]:
                end = self.respond(nxt, value, digit)
                self.assertEqual((end['status'], end['spent'], end['left']), ('same', 2, [end['result']]))
                self.assertFalse(end['adopted'] or end['frozen'])
                self.assertIn('模拟', render(self.m, end))
                leaves.add(end['result'])
        self.assertEqual(leaves, self.r['behaviors'].keys())

    def test_parked_and_aliases(self):
        old = self.first
        held = self.respond(old, 'defer', '先不定')
        self.assertEqual((held['status'], held['left'], held['spent']), ('blocked', old['left'], 1))
        terms = dict(deferred_traces=[list('rrrt')])
        d = start(self.m, self.r, Budget(), terms=terms, mode='greedy')
        self.assertEqual(d['deferred'], held['deferred'])
        self.assertEqual(d['shown']['prompt']['steps'], list('trt'))
        self.assertEqual(self.respond(d, 'yes', '1')['status'], 'blocked')
        with self.assertRaisesRegex(ValueError, '暂缓经过'):
            start(self.m, self.r, Budget(), terms=dict(deferred_traces=[list('tt')]))
        with self.assertRaisesRegex(ValueError, '撤掉'):
            start(self.m, self.r, Budget(), terms=dict(terms, omit=held['deferred']))

    def test_no_plan_from_samples_or_cutoff(self):
        for limit in (0, 1):
            r = solve(self.m, Budget(), enumerate_limit=limit, explain=False)
            self.assertEqual(r['status'], 'ask')
            with self.assertRaisesRegex(Limit, '原来的一问'):
                start(self.m, r, Budget())
            self.assertTrue(r['question'])
        with self.assertRaises(Limit):
            translate(self.m, self.r, Budget(), capacity=3)
        with self.assertRaises(Limit):
            translate(self.m, self.r, Budget(work=1))
        budget = start(self.m, self.r, Budget(), max_cost=1)
        self.assertEqual((budget['status'], budget['shown']), ('unknown', None))

    def test_one_proven_behavior_without_enumeration(self):
        m = sample()
        m['source'] += '签到后可以入场。'
        for word in ('rt', 'trt'):
            m['examples'].append(dict(id=word, quote='签到后可以入场', trace=list(word),
                                      allow=True, status='given'))
        r = solve(m, Budget(), explain=False)
        self.assertFalse(r['enumeration']['complete'])
        d = start(m, r, Budget())
        self.assertEqual((d['status'], d['shown']), ('same', None))
        self.assertIn('最多为 2 个', render(m, d))

    def test_recheck_graph_scope_names_and_examples(self):
        r = deepcopy(self.r)
        r['behaviors'][r['reference']]['visible']['rows'][0][1] = None
        with self.assertRaisesRegex(ValueError, '可观察图'):
            translate(self.m, r, Budget())
        with self.assertRaisesRegex(ValueError, '更新字段'):
            translate(self.m, dict(self.r, history=dict(self.r['history'], update_fields=['flag'])), Budget())
        m = sample()
        m['actions']['r']['text'] = '刷卡入场。'
        with self.assertRaisesRegex(ValueError, '重名'):
            translate(m, dict(self.r, input=digest(m)), Budget())
        m = sample()
        m['examples'][1]['allow'] = True
        with self.assertRaisesRegex(ValueError, '给定样例'):
            translate(m, dict(self.r, input=digest(m)), Budget())

    def test_cli_grouped_updates_and_stale_sources(self):
        m = sample()
        m['actions']['r']['set'] = ['flag']
        py = [sys.executable, '-I', '-B', '-X', 'utf8']
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source, learned, first = root / 'model.json', root / 'learned', root / 'first'
            source.write_text(json.dumps(m), encoding='utf8')
            subprocess.run([*py, SCRIPTS / 'memory_learn.py', source, '--out', learned, '--enumerate', '64',
                            '--read-before', 'flag'], check=True, capture_output=True)
            subprocess.run([*py, SCRIPTS / 'interview.py', learned, '--mode', 'greedy', '--out', first],
                           check=True, capture_output=True)
            d = read(first / 'session.json')
            self.assertEqual((d['status'], d['work']['update_fields']), ('ask', ['flag']))
            self.assertEqual(read(first / 'reply.json'), answer_card(d))
            self.assertEqual(read(first / 'catalog.json'), d['work']['scenes'])
            r = read(learned / 'memory.json')
            r['modules']['memory_behavior'] = 'old'
            r.pop('seal')
            r['seal'] = digest(r)
            (learned / 'memory.json').write_text(json.dumps(r), encoding='utf8')
            with self.assertRaisesRegex(ValueError, '变化'):
                load_report(learned)


if __name__ == '__main__':
    unittest.main()
