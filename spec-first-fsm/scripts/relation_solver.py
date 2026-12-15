"""Symbolic and concrete small examples over a shared typed relation language."""
from itertools import product
import time

import z3 as z

from premises import Limit
from relation_language import respects
from spec_only import require


class Context:
    def __init__(self, b):
        self.b = b
        self.calls = self.unsat = 0
        self.elapsed = 0.0

    def sat(self, solver):
        self.b.check()
        start = time.perf_counter()
        timeout = int((self.b.until - start) * 1000)
        if timeout <= 0:
            raise Limit('关系求解超时')
        solver.set(timeout=timeout)
        verdict = solver.check()
        self.elapsed += time.perf_counter() - start
        self.calls += 1
        self.b.check()
        if verdict == z.unknown:
            raise Limit('Z3 未决，' + solver.reason_unknown())
        self.unsat += int(verdict == z.unsat)
        return verdict == z.sat

    def stats(self):
        return dict(calls=self.calls, unsat=self.unsat, check_ms=round(self.elapsed * 1000, 3))


def at_most(xs, k):
    return z.AtMost(*xs, k) if xs else z.BoolVal(True)


def _quantity(solver, active, row, mode):
    if mode in ('one', 'some'):
        solver.add(z.Implies(active, z.Or(*row)))
    if mode in ('one', 'lone'):
        solver.add(at_most(row, 1))


class Domain:
    """Source subject is object 0. A sort may be empty unless otherwise required."""
    def __init__(self, m, scope, ctx, *, tag='', solver=None):
        require(type(scope) is int and 1 <= scope <= 4, '每类对象最多 1 至 4 个')
        self.m, self.scope, self.ctx, self.cache = m, scope, ctx, {}
        ar = self.ar = range(scope)
        s = self.s = z.Solver() if solver is None else solver
        self.live, self.table = {}, {}
        for i, t in enumerate(sorted(m['types'])):
            ctx.b.check(1 + scope)
            row = self.live[t] = [z.Bool(f'{tag}u{i}_{x}') for x in ar]
            for p, q in zip(row, row[1:]):
                s.add(z.Implies(q, p))
        s.add(self.live[m['task']['from']][0])
        for i, (k, r) in enumerate(sorted(m['links'].items())):
            ctx.b.check(1 + scope ** 2)
            matrix = self.table[k] = {(x,y): z.Bool(f'{tag}a{i}_{x}_{y}') for x, y in product(ar, repeat=2)}
            src, dst = self.live[r['from']], self.live[r['to']]
            for (x, y), bit in matrix.items():
                s.add(z.Implies(bit, z.And(src[x], dst[y])))
            for x in ar:
                _quantity(s, src[x], [matrix[x,y] for y in ar], r.get('out', 'set'))
                _quantity(s, dst[x], [matrix[y,x] for y in ar], r.get('back', 'set'))
        for law in m.get('laws', ()):
            ctx.b.check(1 + scope ** 2)
            for x in ar:
                left, right = (self.image(tuple(law[k]), x) for k in ('left', 'right'))
                for a, c in zip(left, right):
                    s.add(a == c if law['op'] == 'equal' else z.Implies(a, c if law['op'] == 'subset' else z.Not(c)))

    def bit(self, edge, i, j):
        return self.table[edge[1:]][j,i] if edge.startswith('~') else self.table[edge][i,j]

    def image(self, path, x=0):
        """Boolean product at a fixed subject. Return one bit per possible object."""
        key = (path, x)
        if key not in self.cache:
            ar = self.ar
            self.ctx.b.check(1 + len(ar) ** 2)
            if len(path) == 1:
                value = [self.bit(path[0], x, y) for y in ar]
            else:
                prev = self.image(path[:-1], x)
                value = [z.Or(*(z.And(prev[i], self.bit(path[-1], i, y)) for i in ar)) for y in ar]
            self.cache[key] = value
        return self.cache[key]

    def duplicate(self, path):
        """Two different derivations for a single endpoint must split at an inner node."""
        clauses = []
        for i in range(1, len(path)):
            self.ctx.b.check(1 + self.scope ** 2)
            left = self.image(path[:i])
            right = [self.image(path[i:], x) for x in self.ar]
            for y in self.ar:
                routes = [z.And(left[x], right[x][y]) for x in self.ar]
                clauses.append(z.Not(at_most(routes, 1)))
        return z.Or(*clauses)

    def decode(self, model):
        def true(bit):
            return z.is_true(model.eval(bit, model_completion=True))
        counts = {t: sum(map(true, cells)) for t, cells in self.live.items()}
        facts = {k: [list(ij) for ij, bit in cells.items() if true(bit)] for k, cells in self.table.items()}
        world = dict(counts=counts, facts=facts)
        respects(self.m, world, self.scope, self.ctx.b)
        return world

    def smallest(self, condition, *, extra=()):
        """Minimum object count, then edge count. No Optimize approximation or timeout guesses."""
        s = self.s
        s.push()
        try:
            s.add(condition)
            if not self.ctx.sat(s):
                return None
            model = s.model()
            groups = ([x for cells in self.live.values() for x in cells],
                      [x for cells in self.table.values() for x in cells.values()], *extra)
            for group in groups:
                lower = 0
                upper = sum(z.is_true(model.eval(x, model_completion=True)) for x in group)
                while lower < upper:
                    mid = (lower + upper) // 2
                    s.push()
                    try:
                        s.add(at_most(group, mid))
                        if self.ctx.sat(s):
                            model = s.model()
                            upper = mid
                        else:
                            lower = mid + 1
                    finally:
                        s.pop()
                s.add(at_most(group, lower))
            return self.decode(model)
        finally:
            s.pop()
