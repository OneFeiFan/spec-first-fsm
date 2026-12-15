"""SMT encoding for a bounded success-history memory over a known visible action model."""
from collections import defaultdict
import time

import z3 as z

from memory_evidence import project
from premises import Limit


class Checks:
    def __init__(self, b):
        self.b = b
        self.count = self.unsat = 0
        self.elapsed = 0.0

    def sat(self, solver):
        self.b.check()
        start = time.perf_counter()
        ms = int((self.b.until - start) * 1000)
        if ms <= 0:
            raise Limit('记忆学习达到时间预算')
        solver.set(timeout=ms)
        result = solver.check()
        self.elapsed += time.perf_counter() - start
        self.count += 1
        self.b.check()
        if result == z.unknown:
            raise Limit('Z3 未决，' + solver.reason_unknown())
        if result == z.unsat:
            self.unsat += 1
        return result == z.sat

    def stats(self):
        return dict(calls=self.count, unsat=self.unsat, check_ms=round(self.elapsed * 1000, 3))


class Fit:
    """The table is total on potential decisions, even where no trace has visited yet."""
    def __init__(self, m, h, visible, size, checks, *, tag=''):
        b = checks.b
        self.k, self.target, self.fields = size, h['target'], h['features']
        self.updates = h['update_fields']
        self.events = sorted(m['actions'])
        self.checks, self.b = checks, b
        self.start, self.graph, _, contexts = visible
        columns = sorted({project(self.fields, s) for s in contexts})
        b.check(1 + size * (len(columns) + len(m['actions']) + len(h['prefixes'])))
        s = self.solver = z.Solver()
        self.delta = {}
        if self.updates:
            entries = set()
            for state, edges in self.graph.items():
                b.check(len(edges) + len(self.updates) + 1)
                before = project(self.updates, state)
                entries.update((a, before) for a in edges)
        else:
            entries = {(a, '') for a in self.events}
        for i, a in enumerate(sorted(entries)):
            b.check(size)
            ds = [z.Int(f'{tag}d{i}_{q}') for q in range(size)]
            self.delta[a] = ds
            s.add(*(z.And(d >= 0, d < size) for d in ds))
        self.allow = {}
        for i, bits in enumerate(columns):
            b.check(size)
            self.allow[bits] = [z.Bool(f'{tag}o{i}_{q}') for q in range(size)]
        # Symmetry breaking follows first use *in training prefixes*. Other
        # memory states stay unconstrained, including when probing larger k.
        states = [z.Int(f'{tag}p{i}') for i in range(len(h['prefixes']))]
        s.add(states[0] == 0)
        maximum = z.IntVal(0)
        for i in range(len(states)):
            b.check(1 + len(h['edges'][i]) * size)
            if i:
                x = states[i]
                s.add(x >= 0, x < size, x <= maximum + 1)
                updated = z.Int(f'{tag}max{i}')
                s.add(updated == z.If(x > maximum, x, maximum))
                maximum = updated
            for event, child in h['edges'][i].items():
                for q, d in enumerate(self.delta[event, h['update_before'][i]]):
                    s.add(z.Implies(states[i] == q, states[child] == d))
            for bits, j in h['labels'][i].items():
                for q, allow in enumerate(self.allow[bits]):
                    s.add(z.Implies(states[i] == q, allow == h['observations'][j]['allow']))
        b.check()

    def candidate(self, model=None):
        b = self.b
        if model is None:
            model = self.solver.model()

        def values(items, convert):
            b.check(len(items))
            return [convert(model.eval(v, model_completion=True)) for v in items]

        delta = {a: {} for a in self.events}
        for (a, before), row in self.delta.items():
            delta[a][before] = values(row, lambda x: x.as_long())
        answer = dict(size=self.k, target=self.target, features=self.fields,
                      allow={c: values(row, z.is_true) for c, row in self.allow.items()})
        if self.updates:
            return dict(answer, delta=delta, update_fields=self.updates)
        return dict(answer, delta={a: row[''] for a, row in delta.items()})

    def cell(self, machine, event, q):
        name, bits = event
        row = machine['delta'][name]
        return (row[bits] if self.updates else row)[q]

    def reference(self, machine):
        """Reachable product of visible facts and a fixed memory; all enabled edges."""
        queue = [(self.start, 0)]
        ids, nodes = {queue[0]: 0}, []
        used_delta, used_allow = set(), set()
        for state, q in queue:
            self.b.check(1 + len(self.fields) + len(self.graph[state]) + len(self.updates))
            labels = {}
            bit = ok = None
            before = project(self.updates, state)
            for a, post in sorted(self.graph[state].items()):
                if a == self.target:
                    bit = project(self.fields, state)
                    ok = machine['allow'][bit][q]
                    used_allow.add((bit, q))
                    if not ok:
                        continue
                event = a, before
                used_delta.add((event, q))
                pair = post, self.cell(machine, event, q)
                if pair not in ids:
                    ids[pair] = len(queue)
                    queue.append(pair)
                labels[event] = ids[pair]
            nodes.append((bit, ok, labels))
        return nodes, used_delta, used_allow

    def exclude(self, machine):
        """Ignore every unwitnessed table cell. Equal visible behaviors may still use different encodings."""
        _, ds, os = self.reference(machine)
        b = self.b
        b.check(len(ds) + len(os))
        tests = [self.delta[a][q] != self.cell(machine, a, q) for a, q in sorted(ds)]
        tests += [self.allow[c][q] != machine['allow'][c][q] for c, q in sorted(os)]
        self.solver.add(z.Or(*tests))

    def frontier(self, ref, max_depth, progress):
        """Compare *every* fitting completion against ref, without first listing them.

        Each Boolean formula describes the parameter valuations for which a
        pair of states can be reached after d common successes. End as soon as
        one final decision can differ. Earlier UNSAT checks prove commonality.
        """
        nodes, _, _ = self.reference(ref)
        # A shortest separating path contains no repeated product state.
        max_steps = len(nodes) * self.k
        progress.update(product_bound=max_steps, compared_through=0, reference_nodes=len(nodes))
        layer = {(0, 0): z.BoolVal(True)}
        solver, b = self.solver, self.b
        for depth in range(min(max_steps, max_depth)):
            tests = []
            for (i, q), reachable in layer.items():
                b.check()
                bits, ok, _ = nodes[i]
                if bits is not None:
                    tests.append(z.And(reachable, self.allow[bits][q] != ok))
            if tests:
                solver.push()
                try:
                    solver.add(z.Or(*tests))
                    if self.checks.sat(solver):
                        return self.candidate(), depth + 1
                finally:
                    solver.pop()
            progress['compared_through'] = depth + 1
            if depth + 1 >= max_steps:
                return None, None
            incoming = defaultdict(list)
            # The target may be followed iff allowed in ref. At this depth
            # UNSAT just proved every reachable completion agrees with ref.
            for (i, q), reachable in layer.items():
                for a, nxt in nodes[i][2].items():
                    b.check(1 + self.k)
                    for t in range(self.k):
                        incoming[nxt, t].append(z.And(reachable, self.delta[a][q] == t))
            if not incoming:
                return None, None
            layer = {key: z.Or(*sources) for key, sources in sorted(incoming.items())}
        raise Limit('尚未达到可证明等价的长度，未发现差异不代表以后也相同')
