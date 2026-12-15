"""Independent exhaustive reference for projection determinacy on tiny domains."""
from itertools import combinations, product
from math import prod


def oracle(m, views, query, *, max_cells=12):
    """Return the least total rows in an indistinguishable pair, or None.

    max_cells bounds the number of possible rows before enumerating subsets.
    """
    fields = m['fields']
    domains = [field['values'] for field in fields.values()]
    count = prod(map(len, domains))
    if count > max_cells:
        raise ValueError(f'{count} possible rows exceed max_cells={max_cells}')

    index = {name: i for i, name in enumerate(fields)}

    def columns(names):
        return tuple(index[name] for name in names)

    visible = [columns(view) for view in views]
    target = columns(query)
    required = [(index[name], len(field['values'])) for name, field in fields.items()
                if field.get('cover', False)]
    dependencies = [(columns(fd['left']), columns(fd['right'])) for fd in m.get('fds', [])]

    def project(table, cols):
        return frozenset(tuple(row[i] for i in cols) for row in table)

    rows = list(product(*domains))
    first = {}
    best = None
    for size in range(1, count + 1):
        for table in combinations(rows, size):
            if any(len({row[i] for row in table}) < n for i, n in required):
                continue
            # An FD holds iff adding the right side never splits a left-side group.
            if any(len(project(table, left)) != len(project(table, left + right))
                   for left, right in dependencies):
                continue
            key = tuple(project(table, view) for view in visible)
            answer = project(table, target)
            # The first table is smallest in this group. Any distinguishing
            # pair has at least one member whose answer differs from its answer.
            prev_size, prev_answer = first.setdefault(key, (size, answer))
            if prev_answer != answer:
                total = prev_size + size
                if best is None or total < best:
                    best = total
    return best
