"""Targeted graph projection checks. Listed examples do not close the business domain."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from path_context import infer
from possibilities import explore, brief
from contrast import read


def run_case(paths, excluded=()):
    return infer('处理', dict(anchor='处理',examples=[list(p) for p in paths],
                            excluded=[list(p) for p in excluded]))


class Paths(unittest.TestCase):
    def test_same_step_two_sources(self):
        data = read(Path(__file__).resolve().parents[1]/'spec-first-fsm/assets/possibilities/return-route.json')
        out = explore(data)
        result = out['paths']
        self.assertEqual(result['status'], 'ask')
        self.assertEqual((result['observed'],result['graph_paths']), (2,4))
        self.assertEqual(result['path'], ['还到别处','登记归还','直接上架'])
        self.assertEqual(result['deviation']['at'],1)
        self.assertIn('来自拼接', brief(out))

    def test_finished_context_and_unbounded(self):
        r = run_case(['AXY','BX'])
        self.assertEqual(r['path'],list('AX'))
        self.assertIsNone(r['deviation']['step'])
        loop = run_case(['XX'])
        self.assertTrue(loop['unbounded'])
        self.assertEqual(loop['path'], ['X'])
        self.assertIsNone(loop['graph_paths'])

    def test_known_answer_and_no_extra(self):
        r = run_case(['ABC','DBE'], ['ABE','EBF'])
        self.assertEqual((r['status'],r['excluded_matches']), ('conflict',1))
        self.assertEqual(r['path'],list('ABE'))
        clean = run_case(['AZ','AZ','BZ'])
        self.assertEqual((clean['status'],clean['graph_paths']), ('review',2))
        with self.assertRaises(ValueError):
            run_case(['BX'],['BX'])

    def test_two_directions_and_one_already_listed(self):
        r = run_case(['AGXB','CGXD','CGXB'])
        self.assertEqual(r['status'], 'ask')
        mix = r['crossings']
        self.assertTrue(mix['exhausted'])
        self.assertEqual([p['path'] for p in mix['candidates']], [list('AGXD')])
        both = run_case(['AGXB','CGXD'])
        self.assertEqual({''.join(p['path']) for p in both['crossings']['candidates']},
                         {'AGXD','CGXB'})

    def test_required_context(self):
        r = run_case(['AGXB','CGXD'],['CGXB'])
        self.assertEqual(r['minimum_suffix'], 3)
        self.assertNotIn('crossings',r)
        self.assertEqual(run_case(['AXY','BX'],['AX'])['minimum_suffix'],2)
        self.assertEqual(run_case(['XX'],['XXX'])['minimum_suffix'],2)

    def test_duplicate_node_inside_one_route(self):
        r = run_case(['AXYXB'])
        self.assertEqual(r['path'],list('AXB'))
        self.assertEqual((r['deviation']['at'],r['deviation']['donor_at']), (1,3))


if __name__ == '__main__':
    unittest.main()
