"""Compare Z3 losses, sizes and reconstruction choices with independent subset enumeration."""
from itertools import combinations
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'spec-first-fsm'
sys.path[:0] = [str(ROOT/'scripts'),str(Path(__file__).resolve().parent)]
from view_oracle import oracle
from view_loss import solve,page
from view_space import audit
from reply_review import make
from premises import Budget,Limit


def schema(cols,views,*,deps=(),cover=()):
    return dict(source='合并后照样能查。',fields={k:dict(name=k,values=['甲','乙'],anchor='合并',cover=k in cover) for k in cols},
                views=[dict(columns=list(t),anchor='查') for t in views],
                fds=[dict(left=list(x),right=list(y),anchor='合并后') for x,y in deps])


def subsets(keys):
    for n in range(len(keys)+1):
        for items in combinations(sorted(keys),n):
            yield set(items)


class Views(unittest.TestCase):
    def compare(self,m):
        r = solve(m,Budget())
        self.assertFalse(r['adopted'] or r['frozen'])
        views = [x['columns'] for x in m['views']]
        dims = sorted(m['fields'])
        missing = {}
        add = []
        for cols in subsets(dims):
            if cols and not any(set(q)<=cols for q in missing):
                c = oracle(m,views,sorted(cols))
                if c is not None:
                    missing[tuple(sorted(cols))] = c
            if cols and not any(opt<=cols for opt in add):
                new = [sorted(set(v)|cols) for v in views]
                if oracle(m,new,dims) is None:
                    add.append(cols)
        self.assertEqual({tuple(w['query']):w['total'] for w in r['lost']},missing)
        if missing:
            self.assertTrue(r['reconstruction']['complete'])
            options = r['reconstruction']['choices']
            self.assertEqual({tuple(t['add']) for t in options},{tuple(sorted(t)) for t in add})
            for t in options:
                self.assertEqual(set(t['add']),set(t['loss_if_omitted']))
        return r

    def test_no_pair_is_lost_but_triple_is(self):
        r = self.compare(schema('abc',['ab','ac','bc']))
        self.assertEqual(len(r['lost']),1)
        self.assertEqual(r['lost'][0]['total'],7)
        self.assertEqual(len(r['reconstruction']['choices']),3)

    def test_origin_and_associations(self):
        m = schema('abc',['ab','c'],cover='ab')
        m['origin']='a'
        r = self.compare(m)
        self.assertEqual(len(r['lost']),2)
        self.assertEqual(r['lost'][0]['query'],['a','c'])
        self.assertIn('原来的每一份',page(m,r))

    def test_full_result_through_dependency(self):
        r = self.compare(schema('abc',['ab','bc'],deps=[('b','c')]))
        self.assertEqual(r['status'],'determined_here')
        self.assertNotIn('reconstruction',r)
        r = self.compare(schema('abc',['ab','bc'],deps=[('a','c')]))
        self.assertEqual(r['status'],'loss')

    def test_nonempty_and_cover(self):
        m = schema('ab',['a'],deps=[('a','b')],cover='b')
        m['fields']['a']['values'] = ['甲']
        r = solve(m,Budget())
        self.assertEqual(r['status'],'inconsistent')
        self.assertNotIn('lost',r)
        with self.assertRaisesRegex(ValueError,'依赖'):
            audit(m,[dict(a='甲',b='甲'),dict(a='甲',b='乙')])

    def test_hidden_and_constant_fields(self):
        m = schema('ab',['a'])
        r = self.compare(m)
        self.assertEqual(r['lost'][0]['total'],2)
        m['fields']['b']['values']=['甲']
        r = self.compare(m)
        self.assertEqual(r['status'],'determined_here')

    def test_caps(self):
        m = schema('abcd',['a'])
        for v in m['fields'].values():
            v['values']+=['丙','丁']
        with self.assertRaises(Limit):
            solve(m,Budget())
        with self.assertRaises(Limit):
            solve(schema('ab',['a']),Budget(work=1))
        m['views'][0]['columns']=['a','a']
        with self.assertRaises(ValueError):
            solve(m,Budget())

    def test_incomparable_sizes_and_source_preference(self):
        m = schema('abc',['a','bc'])
        r = self.compare(m)
        self.assertEqual([x['size'] for x in r['reconstruction']['choices']],[1,2])
        m = schema('abc',['a','b'])
        m['origin']='a'
        r = self.compare(m)
        self.assertEqual([x['total'] for x in r['lost']],[4,2])
        self.assertIn('优先展示来源',page(m,r))

    def test_withheld_avoids_copy(self):
        m = schema('ab',['a'])
        m['source'] += '合并去向先不定。'
        a = dict(id='a',kind='context',turn='opening',topic='old',quote='合并后照样能查',statement='背景')
        h = dict(id='h',kind='defer',turn='opening',topic='keep',quote='合并去向先不定',statement='先不决定')
        r = make(dict(id='case',opening=m['source'],turns=[]),dict(claims=[a,h],questions=[]))
        m['record']=dict(seal=r['seal'],topic='keep',anchors={'合并':'a','查':'a'})
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/'model.json').write_text(json.dumps(m),encoding='utf8')
            (p/'review.json').write_text(json.dumps(r),encoding='utf8')
            proc = subprocess.run([sys.executable,'-I','-B','-X','utf8',ROOT/'scripts/view_loss.py',
                                   p/'model.json','--review',p/'review.json','--out',p/'result'],capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertEqual({x.name for x in (p/'result').iterdir()},{'loss.json','scene.md'})
            self.assertEqual(json.loads((p/'result'/'loss.json').read_text('utf8'))['status'],'withheld')


if __name__=='__main__':
    unittest.main(verbosity=2)
