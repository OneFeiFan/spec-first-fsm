"""Replay and compare finite memories for a model checked by learn_rules.target_of.

Only decisions are observable. Within the same model those decisions also
determine the visible facts, since successful writes are fixed. Each success
advances memory by action and any explicitly granted pre-state fields.
A denial leaves facts and memory unchanged.
These checks concern hypothetical machines, never an application or approval.
"""
from collections import deque

from learn_rules import path_to, permitted
from premises import after
from spec_only import require


def _check(m, machine, budget):
    budget.check(1 + len(m['actions']))
    base = {'size', 'target', 'features', 'delta', 'allow'}
    require(isinstance(machine, dict) and machine.keys() in (base, base | {'update_fields'}),
            '记忆机字段不完整或多余')
    updates = machine.get('update_fields', [])
    require(isinstance(updates, list) and all(type(f) is str and f in m['facts'] for f in updates)
            and updates == sorted(set(updates)) and (updates or 'update_fields' not in machine),
            '应指明允许更新记忆时读取的事实')
    k, target = machine['size'], machine['target']
    require(type(k) is int and k >= 1, '记忆状态数必须是正整数')
    require(type(target) is str and target in m['actions'] and
            not m['actions'][target].get('fixed'), '记忆机目标必须是待学习的动作')
    fields = m['actions'][target].get('test', m['facts'])
    budget.check(1 + len(fields))
    require(machine['features'] == sorted(fields), '记忆机字段须与目标动作的可用字段按升序一致')
    delta = machine['delta']
    require(isinstance(delta, dict) and delta.keys() == m['actions'].keys(), '每个动作都需要记忆转移')
    def check_row(row):
        require(isinstance(row, list) and len(row) == k, '每个动作须列出全部记忆转移')
        budget.check(k)
        require(all(type(x) is int and 0 <= x < k for x in row), '记忆后继编号无效')
    for rows in delta.values():
        if updates:
            require(isinstance(rows, dict), '需要按操作前的可见值区分更新')
            for bits, row in rows.items():
                budget.check(1 + len(updates))
                require(type(bits) is str and len(bits) == len(updates) and set(bits) <= {'0', '1'},
                        '更新记忆的取值组合无效')
                check_row(row)
        else:
            check_row(rows)
    require(isinstance(machine['allow'], dict), '许可表应为对象')
    for bits, row in machine['allow'].items():
        budget.check(1 + len(fields) + k)
        require(type(bits) is str and len(bits) == len(fields) and set(bits) <= {'0', '1'},
                '许可表的字段位串无效')
        require(isinstance(row, list) and len(row) == k and all(type(x) is bool for x in row),
                '许可表须为每个记忆状态列出布尔结果')


def _start(m):
    return frozenset(m['initial']), 0


def next_memory(machine, action, before, q):
    row = machine['delta'][action]
    if machine.get('update_fields'):
        bits = ''.join('1' if f in before else '0' for f in machine['update_fields'])
        require(bits in row, '记忆表中没有对应的操作前取值')
        row = row[bits]
    return row[q]


def _step(m, machine, state, action):
    """Return the successful successor. None denotes a denial, even for a self-loop."""
    facts, memory = state
    row = m['actions'][action]
    if not permitted(row, facts):
        return None
    if action == machine['target']:
        bits = ''.join('1' if f in facts else '0' for f in machine['features'])
        require(bits in machine['allow'], f'许可表缺少所需行 {bits!r}')
        if not machine['allow'][bits][memory]:
            return None
    return after(row, facts), next_memory(machine, action, facts, memory)


def _run(m, machine, steps, budget):
    state, trace = _start(m), []
    for action in steps:
        budget.check()
        require(type(action) is str and action in m['actions'], '重放遇到未知动作')
        nxt = _step(m, machine, state, action)
        if nxt is not None:
            state = nxt
        trace.append(dict(action=action, allow=nxt is not None, after=sorted(state[0]), memory=state[1]))
    return trace


def replay(m, machine, steps, budget):
    """Start from memory zero and continue even after a denial."""
    _check(m, machine, budget)
    require(isinstance(steps, (list, tuple)), '重放需要动作序列')
    return _run(m, machine, steps, budget)


def audit(m, machine, budget):
    """Validate table shape and all given traces. Assumptions only affect the report."""
    _check(m, machine, budget)
    contrary = []
    for example in m['examples']:
        state, steps = _start(m), example['trace']
        for i, action in enumerate(steps, 1):
            budget.check()
            nxt = _step(m, machine, state, action)
            if (nxt is not None) != (i < len(steps) or example['allow']):
                require(example['status'] == 'assumed', f"记忆机不符合给定样例 {example['id']} 的第 {i} 步")
                contrary.append(example['id'])
                break
            if nxt is not None:
                state = nxt
    return dict(fits_assumed=not contrary, contrary_assumptions=contrary)


def _number(start, successors, width, budget):
    """BFS numbering in fixed action order. Denials carry no new state."""
    ids, queue, rows = {start: 0}, deque([start]), []
    while queue:
        budget.check(1 + width)
        row = []
        for nxt in successors(queue.popleft()):
            if nxt is not None and nxt not in ids:
                ids[nxt] = len(ids)
                queue.append(nxt)
            row.append(ids[nxt] if nxt is not None else None)
        rows.append(row)
    return rows


def canonical(m, machine, budget):
    """Minimal reachable decision graph. Row zero is initial, null means deny and stay."""
    _check(m, machine, budget)
    actions = sorted(m['actions'])

    def successors(state):
        return (_step(m, machine, state, a) for a in actions)

    rows = _number(_start(m), successors, len(actions), budget)
    # After d passes the blocks agree on all decisions up to length d. A
    # shared denial preserves the current pair, so only successes need a block.
    blocks = [0] * len(rows)
    while True:
        groups, refined = {}, []
        for row in rows:
            budget.check(1 + len(row))
            signature = tuple(None if nxt is None else blocks[nxt] for nxt in row)
            refined.append(groups.setdefault(signature, len(groups)))
        if refined == blocks:
            break
        blocks = refined
    quotient = list(groups)  # signatures in order of their assigned block numbers
    return dict(actions=actions, rows=_number(blocks[0], quotient.__getitem__, len(actions), budget))


def distinguish(m, left, right, budget):
    """Shortest disagreement from a common successful prefix, or None for equivalence."""
    _check(m, left, budget)
    _check(m, right, budget)
    actions = sorted(m['actions'])
    start = _start(m), _start(m)
    parents, queue = {start: None}, deque([start])
    while queue:
        pair = queue.popleft()
        budget.check(1 + 2 * len(actions))
        for action in actions:
            x = _step(m, left, pair[0], action)
            y = _step(m, right, pair[1], action)
            if (x is None) != (y is None):
                steps = path_to(pair, parents) + [action]
                a = _run(m, left, steps, budget)
                b = _run(m, right, steps, budget)
                budget.check(len(steps))
                require(action == left['target'] and a[-1]['allow'] != b[-1]['allow'] and
                        all(p['allow'] and q['allow'] and p['after'] == q['after']
                            for p, q in zip(a[:-1], b[:-1])), '无法重放共同前缀及分歧动作')
                return dict(steps=steps, left=a, right=b)
            # Any common denial can be deleted from a distinguishing word.
            if x is not None and (x, y) not in parents:
                parents[x, y] = pair, action
                queue.append((x, y))
    return None
