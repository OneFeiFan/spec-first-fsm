"""Exact counts and one-question minimax splits for upward-closed stage sets.

In a finite partial order, including a stage forces its successors in and
excluding it forces its predecessors out. In either case the remaining
choices are precisely the upsets of the induced order on the remaining
stages. Transitivity makes restricting a closure to a bit mask sufficient.
"""
from collections.abc import Iterable
from operator import add, mul

from premises import Budget, Limit


# Bound the width of each mask and the number of retained mask/count pairs
# even when callers grant an unusually large work budget.
_MAX_STAGES = 4096
_MAX_COUNTS = 50_000


class Family:
    """A fixed reflexive, antisymmetric, transitive relation in arbitrary index order.

    Bit j of up[i] means i <= j. Each public query takes a mask of undecided
    stages. The caller handles consistency and propagation of prior answers.
    Invalid relations and queries raise ValueError. Resource limits raise
    premises.Limit. Only completed, exact counts enter the per-family cache.
    """

    def __init__(self, up: list[int] | tuple[int, ...], budget: Budget):
        self._budget = budget
        budget.check()
        if not isinstance(up, (list, tuple)):
            raise ValueError('阶段后继须按编号给出位掩码列表')
        n = len(up)
        if n > _MAX_STAGES:
            raise Limit('阶段过多，无法保留偏序闭包')
        budget.check(n)
        self.all = (1 << n) - 1
        self.up = tuple(up)
        for i, row in enumerate(self.up):
            if type(row) is not int or not 0 <= row <= self.all or not row & (1 << i):
                raise ValueError('阶段后继位掩码须在范围内且包含自身')
        down = [0] * n
        for i, row in enumerate(self.up):
            budget.check(row.bit_count())
            bit = 1 << i
            pending = row
            while pending:
                other = pending & -pending
                pending ^= other
                j = other.bit_length() - 1
                if i != j and self.up[j] & bit:
                    raise ValueError('不同阶段不能互为后继')
                if self.up[j] & ~row:
                    raise ValueError('阶段后继缺少传递闭包')
                down[j] |= bit
        self.down = tuple(down)
        self._chain = all(a | b == self.all for a, b in zip(self.up, self.down))
        self._antichain = self.up == self.down
        self._counts = {0: 1}
        budget.check()

    def _check(self, free):
        self._budget.check()
        if type(free) is not int or not 0 <= free <= self.all:
            raise ValueError('未定阶段位掩码越界')

    def _parts(self, free):
        """Factor disconnected comparability components or branch on a pivot.

        Separate components admit independent choices, so multiply their
        counts. Otherwise add the two disjoint outcomes for one stage.
        Favor large predecessor/successor cones as a search heuristic only.
        """
        pending = free & -free
        component = score = 0
        while pending:
            self._budget.check()
            bit = pending & -pending
            i = bit.bit_length() - 1
            above, below = free & self.up[i], free & self.down[i]
            component |= bit
            pending = (pending | above | below) & ~component
            size = above.bit_count() * below.bit_count()
            if size > score:
                score, pivot = size, i
        if component != free:
            return mul, component, free ^ component
        return add, free & ~self.up[pivot], free & ~self.down[pivot]

    def count(self, free: int) -> int:
        """Count all upsets including the empty one, using an explicit DFS stack."""
        self._check(free)
        if self._chain:
            return free.bit_count() + 1
        if self._antichain:
            return 1 << free.bit_count()
        stack = [(free, None)]
        while stack:
            self._budget.check()
            mask, parts = stack.pop()
            if mask in self._counts:
                continue
            if parts is None:
                parts = self._parts(mask)
                stack.extend(((mask, parts), (parts[1], None), (parts[2], None)))
            else:
                combine, left, right = parts
                if len(self._counts) >= _MAX_COUNTS:
                    raise Limit('偏序计数的缓存空间不足')
                self._counts[mask] = combine(self._counts[left], self._counts[right])
        return self._counts[free]

    def split(self, free: int, i: int) -> tuple[int, int]:
        """Return counts with stage i included and excluded, in that order."""
        self._check(free)
        if type(i) is not int or not 0 <= i < len(self.up) or not free & (1 << i):
            raise ValueError('只能询问未定阶段')
        yes, no = free & ~self.up[i], free & ~self.down[i]
        total = self._counts.get(free)
        if total is None:
            return self.count(yes), self.count(no)
        # A known total makes just one branch sufficient.
        if yes in self._counts or (no not in self._counts and yes.bit_count() <= no.bit_count()):
            count = self.count(yes)
            return count, total - count
        count = self.count(no)
        return total - count, count

    def best(self, free: int, candidates: Iterable[int]) -> int | None:
        """Minimize the larger remaining count. Keep the first tie, or None if empty."""
        self._check(free)
        choice = worst = None
        for i in candidates:
            remaining = max(self.split(free, i))
            if worst is None or remaining < worst:
                choice, worst = i, remaining
        return choice
