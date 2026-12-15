"""Measure one pass across a fixed set of new, tiny scalar systems."""
from pathlib import Path
import sys
from time import perf_counter
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'spec-first-fsm/scripts'))
from premises import Budget
from scale_guard import bounds,parse_term
try:
    import scale_oracle
except ImportError:
    scale_oracle=None


@unittest.skipUnless(scale_oracle,'请用 Z3 环境核对精确上下界')
class Bounds(unittest.TestCase):
    def test_each_endpoint(self):
        pure=reference=n=empty=0
        for fields,ts in scale_oracle.cases():
            scope={k:dict(dimension='length') for k in fields}
            begin=perf_counter()
            got=bounds(scope,[parse_term(scope,t) for t in ts],Budget())
            mid=perf_counter()
            expect=scale_oracle.oracle(fields,ts)
            end=perf_counter()
            with self.subTest(terms=ts):
                self.assertEqual(got,expect)
            pure+=mid-begin
            reference+=end-mid
            n+=1
            empty+=int(expect is None)
        print(f'{n} cases, {empty} infeasible, Python {1000*pure:.3f} ms, Z3 per endpoint {1000*reference:.3f} ms total')


if __name__=='__main__':
    unittest.main()
