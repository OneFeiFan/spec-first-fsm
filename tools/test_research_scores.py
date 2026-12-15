"""Synthetic scoring inputs. Does not open any blind material."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from research_scores import unmask, summarize


def sample():
    papers, marks, keys = [], [], {}
    for i in range(5):
        row = dict(id=i)
        keys[i] = dict(zip('XY','AB' if i%2 else 'BA'))
        for label, side in keys[i].items():
            prompt = dict(items=[{}, {}, {}],prompt='示例？')
            row[label] = dict(first=prompt,later=prompt)
            flags = dict(extra=[],commit=[],reask=[],withdraw=[],multiple=False,reason='合成')
            hits = [dict(score=1,hit=j,top1=int(j==1),top2=int(j<=2),why='示例') for j in (1,2,3)]
            marks.append(dict(id=i,side=label,key=2,first=hits,later=hits[0].copy(),
                              flags=dict(first=dict(flags,**{'false':[] if side=='A' else [3]}),
                                         later=dict(flags,**{'false':[]}))))
        papers.append(row)
    return papers, marks, keys


class Check(unittest.TestCase):
    def test_anonymous(self):
        g = unmask(*sample())
        a,b = (summarize(g[k]) for k in 'AB')
        self.assertTrue(a['meets'])
        self.assertFalse(b['meets'])
        self.assertEqual(b['first']['false_pct'],33.33)
        self.assertEqual(a['first']['key_full'],[0,5,5])
        self.assertEqual(a['first']['median_chars'],3)
        self.assertEqual(a['first']['top2'],10)
        self.assertEqual(a['later']['top1'],5)

    def test_malformed_ordinal(self):
        p,m,k = sample()
        m[0]['first'][1].update(hit=3)
        with self.assertRaisesRegex(ValueError,'首次'):
            unmask(p,m,k)

    def test_gate_is_not_average(self):
        g = unmask(*sample())['A']
        for change in ('commit','reask','withdraw','multiple'):
            v = deepcopy(g)
            v[1]['later'][change] = 1
            self.assertFalse(summarize(v)['meets'])
        g[1]['first']['marks'][1] = [0, .5, .5]
        self.assertFalse(summarize(g)['meets'])
        self.assertGreater(summarize(g)['first']['pct'],95)


if __name__=='__main__':
    unittest.main(verbosity=2)
