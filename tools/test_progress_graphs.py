"""Fresh agreement checks against explicit graph paths. No production systems."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'spec-first-fsm/scripts'))
from progress_oracle import cases
try:
    import z3
except ImportError:
    z3=None
else:
    import progress_check as pc


@unittest.skipUnless(z3,'需已安装 z3-solver')
class Graphs(unittest.TestCase):
    def check_result(self,m,goal,expected):
        r=pc.analyze(m,goal,ms=5000)
        v=r.get('verification',{})
        line=v.get('method') or v.get('reason') or r.get('reason')
        print(m['name'],goal or 'halt',r['status'],line,r['stats']['elapsed_ms'])
        self.assertEqual(r['status'],'proved' if expected else 'counterexample',line)
        if not expected:
            self.assertIn(v['reason'],('cycle','stuck') if goal else ('cycle',))

    def test_all(self):
        for m,stop,arrive in cases():
            for goal,value in [(None,stop),('Finish',arrive)]:
                with self.subTest(case=m['name'],goal=goal):
                    self.check_result(m,goal,value)


if __name__=='__main__':
    unittest.main()
