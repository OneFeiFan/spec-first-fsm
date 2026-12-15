"""Replay a finite partial-observation certificate directly against a validated model."""
from collections import defaultdict

from spec_only import compile_pred, require


def _record(obj, fields):
    require(type(obj) is dict and obj.keys() == set(fields.split()), f'证书对象字段应为 {fields}')


def _names(xs, allowed, budget):
    require(type(xs) is list, '证书中的编号须用数组')
    budget.check(len(xs))
    require(all(type(x) is str and x in allowed for x in xs), '未知的状态或增益编号')
    require(all(a < b for a, b in zip(xs, xs[1:])), '状态和增益编号须升序且不能重复')
    return frozenset(xs)


def _index(i, nodes):
    require(type(i) is int and 0 <= i < len(nodes), '证书节点编号无效')
    return i


def _beliefs(nodes, winning, states, budget):
    require(type(nodes) is list and nodes, '需要非空节点数组')
    beliefs = []
    for node in nodes:
        budget.check()
        _record(node, 'states rank act results' if winning else 'states responses')
        belief = _names(node['states'], states, budget)
        require(belief, '节点至少需要一个可能状态')
        beliefs.append(belief)
        if winning:
            require(type(node['rank']) is int and node['rank'] >= 0, '秩须为非负整数')
            require(type(node['results']) is list, '动作结果须用数组')
        else:
            require(type(node['responses']) is dict, '反例应按动作列出回执')
    require(len(set(beliefs)) == len(nodes), '多个节点使用了同一组可能状态')
    return beliefs


def audit(m, trial, budget):
    """Check one trial. Only the model's structure and citations are trusted."""
    budget.check()
    status = trial.get('status') if type(trial) is dict else None
    require(type(status) is str and status in ('win', 'lose', 'invalid'), '证书结论无效')
    _record(trial, 'gains status emptied' if status == 'invalid' else 'gains status roots nodes')

    observable = set(m['fields']) - set(m['visible']) - set(m.get('private', []))
    proposals = {a for a, op in m['actions'].items() if op['kind'] == 'proposal'}
    options = ({'see:' + f for f in observable} | {'enable:' + a for a in proposals}
               | {'exclude:' + c for c in m.get('causes', {})})
    gains = _names(trial['gains'], options, budget)
    visible = sorted(set(m['visible']) | {f for f in observable if 'see:' + f in gains})
    enabled = {a for a in m['actions'] if a not in proposals or 'enable:' + a in gains}
    excluded = {c for c in m.get('causes', {}) if 'exclude:' + c in gains}
    states = m['states']

    # Exclusion must preserve even rows outside the certificate or behind disabled actions.
    if status == 'invalid':
        witness = trial['emptied']
        _record(witness, 'state action')
        s, a = witness['state'], witness['action']
        require(type(s) is str and s in states and type(a) is str and a in m['actions'],
                '删空见证的状态或动作未知')
        row = states[s]['moves'][a]
        require(row is not None, '原本禁用的动作不能作为删空见证')
        budget.check(len(row))
        require(all(out.get('cause') in excluded for out in row), '见证行仍有可能结果')
        return True

    domains = {'$': {f: [False, True] for f in m['fields']}}
    goal = compile_pred(m['goal']['test'], domains, '$')
    bad = compile_pred(m['bad']['test'], domains, '$')
    seen, moves = {}, {}
    goals, hazards = set(), set()
    for s, state in states.items():
        budget.check(1 + len(visible) + len(state['moves']))
        values = state['values']
        seen[s] = tuple(values[f] for f in visible)
        if goal(values):
            goals.add(s)
        if bad(values):
            hazards.add(s)
        moves[s] = {}
        for a, row in state['moves'].items():
            if row is None:
                continue
            budget.check(len(row))
            kept = [out for out in row if out.get('cause') not in excluded]
            require(kept, f'排除原因已删空 {s} 的 {a}，只能判为 invalid')
            if a in enabled:
                moves[s][a] = kept

    winning = status == 'win'
    nodes, roots = trial['nodes'], trial['roots']
    beliefs = _beliefs(nodes, winning, states, budget)
    initial = defaultdict(set)
    for s in m['start']:
        initial[seen[s]].add(s)
    classes = set(map(frozenset, initial.values()))
    require(type(roots) is list and roots, '需要非空根节点数组')
    budget.check(len(roots))
    starts = {beliefs[_index(i, nodes)] for i in roots}
    if winning:
        require(len(starts) == len(roots) and starts == classes, '获胜证书须恰好覆盖所有初始观察组')
    else:
        require(len(roots) == 1 and starts <= classes, '失败证书须给出一个完整初始观察组')

    pending, visited = roots.copy(), set()

    def outcomes(belief, action):
        groups = defaultdict(set)
        for s in belief:
            budget.check(len(moves[s][action]))
            for out in moves[s][action]:
                t = out['to']
                groups[out['reply'], seen[t]].add(t)
        return groups

    def follow(edge, groups):
        budget.check(1 + len(visible))
        _record(edge, 'reply seen to')
        reply, obs = edge['reply'], edge['seen']
        require(type(reply) is str and type(obs) is dict and obs.keys() == set(visible)
                and all(type(v) is bool for v in obs.values()), '回执或可见布尔字段有误')
        target = _index(edge['to'], nodes)
        key = reply, tuple(obs[f] for f in visible)
        require(groups.pop(key, None) == beliefs[target], '后继观察重复、不可能或状态集合不完整')
        pending.append(target)
        return target

    while pending:
        i = pending.pop()
        if i in visited:
            continue
        visited.add(i)
        node, belief = nodes[i], beliefs[i]
        unsafe, done = not hazards.isdisjoint(belief), belief <= goals
        common = enabled.copy()
        for s in belief:
            budget.check(1 + len(common))
            common.intersection_update(moves[s])
        if winning:
            require(not unsafe, '获胜路径含有坏状态')
            act, rank, results = node['act'], node['rank'], node['results']
            if done:
                require(act is None and rank == 0 and not results, '全部达标时必须以零秩停止')
                continue
            require(type(act) is str and act in common, '获胜动作必须在所有可能状态都可用')
            groups = outcomes(belief, act)
            require(len(results) == len(groups), '未逐一列出全部后继观察')
            worst = max(nodes[follow(edge, groups)]['rank'] for edge in results)
            require(rank == worst + 1, '秩须比最大后继秩大一')
        else:
            responses = node['responses']
            if unsafe:
                require(not responses, '已含坏状态时反例必须停止')
                continue
            require(not done, '全部达标且安全的节点不能判为失败')
            require(responses.keys() == common, '反例须恰好回应所有统一可用动作')
            for act, edge in responses.items():
                follow(edge, outcomes(belief, act))
    require(len(visited) == len(nodes), '证书含有从根无法到达的节点')
    return True
