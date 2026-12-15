"""Common proof budget. Only UNSAT discharges a universal obligation."""
import time
import z3 as z


class Unproved(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Unproved(reason)


class Budget:
    def __init__(self, ms):
        self.start=time.perf_counter()
        self.end=self.start+ms/1000
        self.calls=0
        self.discharge=0
        self.check_ms=0.0

    def left(self):
        remaining=int((self.end-time.perf_counter())*1000)
        need(remaining>0,"达到证明时间预算")
        return remaining

    def check(self, solver):
        solver.set(timeout=self.left())
        start=time.perf_counter()
        answer=solver.check()
        self.check_ms+=(time.perf_counter()-start)*1000
        self.calls+=1
        self.left()
        if answer==z.unknown:
            raise Unproved("Z3 未决 · "+solver.reason_unknown())
        if answer==z.unsat:
            self.discharge+=1
        return answer==z.sat

    def exclude(self, bad, reason):
        solver=z.Solver()
        solver.add(bad)
        need(not self.check(solver),reason)

    def stats(self):
        return dict(calls=self.calls,unsat=self.discharge,check_ms=round(self.check_ms,2),
                    elapsed_ms=round((time.perf_counter()-self.start)*1000,2))
