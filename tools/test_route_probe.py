"""Small independent checks for typed joining, multiplicity, review and minimum examples."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path.insert(0, str(ROOT / 'scripts'))
from contrast import read
from premises import Budget, Limit
from relation_language import respects
from relation_solver import Context, Domain
from reply_review import make
from route_probe import find, page
from spec_only import digest


def sample():
    source = '每片茶园都有登记人。农场还有现在的负责人，收成分给谁。'
    return {'source': source, 'types': {'g':'茶园', 'p':'人'},
            'links': {k: {'from':'g', 'to':'p', 'anchor':v, 'name':v} for k,v in
                      [('early','登记人'),('now','现在的负责人')]},
            'task': {'from':'g','to':'p','anchor':'收成','ask':'收成怎么分'}}


def run(m, **kw):
    return find(m, Budget(), **kw)


class Routes(unittest.TestCase):
    def test_independent_smallest_pair(self):
        # For one garden it suffices to enumerate all subsets of the people.
        # A second garden cannot change outgoing links or improve this objective.
        for law in ('subset', 'disjoint', 'equal', None):
            m = sample()
            if law:
                m['laws'] = [dict(left=['early'], op=law, right=['now'], anchor='收成')]
            r = run(m)
            expected = {}
            for n in range(3):
                for flags in product([0,1], repeat=2*n):
                    a, b = [{i for i in range(n) if flags[i+j*n]} for j in (0,1)]
                    if law and not {'subset':a<=b, 'disjoint':not a&b, 'equal':a==b}[law]:
                        continue
                    if a != b:
                        priority = 0 if len(a)==len(b)==1 else 1 if a and b else 2
                        expected.setdefault('pair', []).append((priority, n+1, sum(flags)))
                    for k, ends in [('early',a),('now',b)]:
                        if len(ends) != 1:
                            expected.setdefault((k, 'many' if ends else 'missing'), []).append((n+1,sum(flags)))
            found = {}
            for row in r['witnesses']:
                cost = (sum(row['world']['counts'].values()), sum(map(len, row['world']['facts'].values())))
                if len(row['answers']) == 2:
                    found['pair'] = (('different','groups','partial').index(row['kind']), *cost)
                else:
                    found[row['answers'][0]['path'][0],row['kind']] = cost
            self.assertEqual({k:min(v) for k,v in expected.items()}, found)
            self.assertEqual(len(r['same']), int(law=='equal'))

    def test_source_fixed_and_shortage(self):
        m = sample()
        m['links']['early']['out'] = 'one'
        m['links']['now']['out'] = 'one'
        m['laws'] = [dict(left=['early'], op='disjoint', right=['now'], anchor='收成')]
        self.assertEqual(run(m, scope=1)['status'], 'infeasible_here')
        r = run(m)
        self.assertEqual([x['kind'] for x in r['witnesses']], ['different'])
        self.assertIn('恰好一个', page(m,r))
        x = deepcopy(r['witnesses'][0]['world'])
        x['facts']['early'] = x['facts']['now']
        with self.assertRaisesRegex(ValueError, '约束'):
            respects(m,x,2,Budget())
        with self.assertRaises(ValueError):
            run(m, scope=1, hops=0)

    def test_partial_distinct_from_group(self):
        m = sample()
        m['links']['now']['out'] = 'one'
        m['links']['early']['out'] = 'lone'
        m['laws'] = [dict(left=['early'], op='subset', right=['now'], anchor='收成')]
        r = run(m)
        self.assertEqual(sorted(x['kind'] for x in r['witnesses']), ['missing', 'partial'])

    def test_inverse_requires_repeated_edge(self):
        m = sample()
        del m['links']['early']
        m['task']['to'] = 'g'
        r = run(m, hops=2)
        self.assertEqual(r['status'], 'unlinked')
        self.assertIn('最多用一次', page(m,r))
        r = run(m, hops=2, reuse=True)
        self.assertEqual(r['paths'], [['now', '~now']])
        self.assertEqual({x['kind'] for x in r['witnesses']}, {'many','missing','duplicate'})
        item = next(x for x in r['witnesses'] if x['kind']=='duplicate')
        self.assertEqual(item['answers'][0]['derivations'], [[0,0,0],[0,1,0]])

    def test_two_proofs_of_one_person(self):
        m = sample()
        m['types']['o'] = '农场'
        m['links']['early']['to'] = 'o'
        m['links']['now']['from'] = 'o'
        m['links']['now']['out'] = 'one'
        r = run(m)
        item = next(x for x in r['witnesses'] if x['kind']=='duplicate')
        self.assertEqual(item['world']['counts'], {'g':1, 'o':2, 'p':1})
        self.assertEqual(item['answers'][0]['results'], [0])
        m['links']['now']['back'] = 'lone'
        self.assertNotIn('duplicate', [x['kind'] for x in run(m)['witnesses']])

    def test_timeout_balances_solver(self):
        class Early(Context):
            def sat(self, solver):
                if solver.num_scopes() == 2:
                    raise Limit('timed out during optimization')
                return super().sat(solver)
        d = Domain(sample(), 2, Early(Budget()))
        before = str(d.s.assertions())
        with self.assertRaises(Limit):
            d.smallest(d.image(('early',))[1])
        self.assertEqual(d.s.num_scopes(), 0)
        self.assertEqual(str(d.s.assertions()), before)

    def test_source_and_budget(self):
        m = sample()
        m['task']['anchor']='分成'
        with self.assertRaisesRegex(ValueError,'逐字'):
            run(m)
        m = sample()
        m['laws'] = [dict(left=['now'], op='equal', right=['early'],anchor='收成')]
        b = Budget()
        Domain(m, 2, Context(b))
        m['laws'] *= 2
        with self.assertRaises(Limit):
            Domain(m,2,Context(Budget(work=b.used)))

    def test_contextual_hold_then_withdrawal(self):
        m = sample()
        data = dict(id='g',opening=m['source'],turns=[dict(id='q', question='选哪位？', reply='这件事先不定。')])
        base = dict(id='base',topic='description',kind='context',quote=m['source'],statement='茶园说明',turn='opening')
        hold = dict(id='hold',topic='who',kind='defer',quote='这件事先不定',statement='暂缓',turn='q')
        rec = make(data,dict(claims=[base, hold],questions=[]))
        m['source'] += '\n这件事先不定。'
        m['record'] = dict(seal=rec['seal'], topic='who',anchors={x['anchor']:'base' for x in
                            [m['task'], *m['links'].values()]})
        r = run(m,review=rec)
        self.assertEqual((r['status'],r['solver']['calls']),('withheld',0))
        self.assertEqual(r['review']['state'],'deferred')
        data2 = deepcopy(data)
        text = '我撤回暂缓的要求。'
        data2['turns'].append(dict(id='p',question='还有补充吗？',reply=text))
        change = dict(id='end',topic='who',kind='withdraw',quote=text,statement='撤回',turn='p',replaces=['hold'])
        rec2 = make(data2,dict(claims=[base,hold,change],questions=[]),rec)
        m['source'] += '\n' + text
        with self.assertRaises(ValueError):
            run(m,review=rec2)
        m['record']['seal'] = rec2['seal']
        self.assertEqual(run(m, review=rec2)['status'],'conditional')

    def test_cli_incomplete(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'incomplete'
            p = subprocess.run([sys.executable,'-I','-B','-X','utf8',ROOT/'scripts/route_probe.py',
                                ROOT/'assets/induction/roster.json','--out',out,'--work','1'],capture_output=True)
            self.assertEqual(p.returncode,3,p.stderr)
            r = read(out / 'routes.json')
            self.assertEqual(r.pop('seal'),digest(r))
            self.assertEqual(r['status'],'unknown')
            self.assertNotIn('witnesses', r)


if __name__ == '__main__':
    unittest.main(verbosity=2)
