"""Independent integer max-flow reference for small balance problems."""

from collections import deque


def gap(edges, need, returned):
    """Return the minimum total unmet need.

    Counts are nonnegative integers. Each zero-based pair (i, j) permits
    units of returned[j] to satisfy need[i], one for one. Duplicate pairs
    have no effect. The caller's counts are left unchanged.
    """
    n, m = len(need), len(returned)
    source, sink = n + m, n + m + 1
    residual = [{} for _ in range(sink + 1)]

    def connect(u, v, capacity):
        if type(capacity) is not int or capacity < 0:
            raise ValueError("counts must be nonnegative integers")
        residual[u][v] = capacity
        residual[v][u] = 0

    # Source and sink capacities prevent either side from being used twice.
    for i, count in enumerate(need):
        connect(source, i, count)
    for j, count in enumerate(returned):
        connect(n + j, sink, count)
    for i, j in edges:
        if type(i) is not int or type(j) is not int or not (0 <= i < n and 0 <= j < m):
            raise ValueError(f"invalid edge {(i, j)!r}")
        connect(i, n + j, min(need[i], returned[j]))

    missing = sum(need)
    while missing:
        # Edmonds-Karp. A reverse arc can undo an earlier assignment.
        parent = {source: None}
        queue = deque([source])
        while queue and sink not in parent:
            u = queue.popleft()
            for v, capacity in residual[u].items():
                if capacity and v not in parent:
                    parent[v] = u
                    queue.append(v)
        if sink not in parent:
            break

        path = []
        v = sink
        while v != source:
            u = parent[v]
            path.append((u, v))
            v = u
        amount = min(residual[u][v] for u, v in path)
        for u, v in path:
            residual[u][v] -= amount
            residual[v][u] += amount
        missing -= amount
    return missing
