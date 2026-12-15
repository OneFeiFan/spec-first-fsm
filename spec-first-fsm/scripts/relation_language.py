"""Small typed binary relations. Explicit replay has no Z3 dependency."""
from collections import defaultdict
from spec_only import require, keys, label


def _source(item, m):
    require(label(item['anchor']) and item['anchor'] in m['source'], '需要能在原话中逐字找到的引文')


def _table(t, title):
    require(isinstance(t, dict) and t and all(label(k) and k.isidentifier() for k in t), title + '需要短代号')


def ends(m, edge):
    require(label(edge), '关系代号无效')
    inv, key = edge.startswith('~'), edge.removeprefix('~')
    require(key in m['links'], '关系不存在 ' + edge)
    r = m['links'][key]
    return (r['to'], r['from']) if inv else (r['from'], r['to'])


def validate(m, b):
    keys(m, 'source types links task', 'laws record')
    require(label(m['source']), '需要原话')
    b.check(1 + len(m['source']) // 256 + len(m['types']) + len(m['links']))
    _table(m['types'], '对象')
    _table(m['links'], '关系')
    for t in (m['types'].values(), [v['name'] for v in m['links'].values()]):
        require(all(map(label, t)) and len(t) == len(set(t)), '同一类名称需要明确区分')
    q = m['task']
    keys(q, 'anchor from to ask')
    require(label(q['ask']), '缺少这件事要确定的业务结果')
    for x in [q, *m['links'].values()]:
        b.check()
        _source(x, m)
        require(all(x[k] in m['types'] for k in ('from', 'to')), '需要关系两侧的对象类型')
    for r in m['links'].values():
        keys(r, 'anchor from to name', 'out back')
        require(all(r.get(k, 'set') in ('one', 'lone', 'some', 'set') for k in ('out', 'back')), '关系数量无效')
    laws = m.get('laws', [])
    require(isinstance(laws, list), '额外条件应逐条列出')
    for law in laws:
        b.check()
        keys(law, 'anchor left right op')
        _source(law, m)
        require(law['op'] in ('equal', 'subset', 'disjoint'), '仅支持相同结果、包含或互斥')
        for k in ('left', 'right'):
            path = law[k]
            require(isinstance(path, list) and 1 <= len(path) <= 6, '约束路径限 1 至 6 步')
            e = [ends(m, a) for a in path]
            require(all(i[1] == j[0] for i, j in zip(e, e[1:])), '约束路径中间类型不一致')
        l, r = law['left'], law['right']
        require(ends(m, l[0])[0] == ends(m, r[0])[0] and ends(m, l[-1])[1] == ends(m, r[-1])[1],
                '只比较相同起点类型与终点类型')


def paths(m, hops, b, *, reuse=False):
    """Nonempty oriented trails (walks if reuse is on) from subject to outcome type."""
    require(type(hops) is int and 1 <= hops <= 6, '搜索长度限 1 至 6 步')
    arcs = defaultdict(list)
    for key in sorted(m['links']):
        for e in (key, '~' + key):
            b.check()
            src, dst = ends(m, e)
            arcs[src].append((e, dst, key))

    def visit(prefix, here, used):
        if prefix and here == m['task']['to']:
            yield prefix
        if len(prefix) < hops:
            for step, dst, key in arcs[here]:
                b.check()
                if reuse or key not in used:
                    yield from visit(prefix + (step,), dst, used | {key})
    return sorted(visit((), m['task']['from'], set()), key=lambda p: (len(p), p))


def pairs(facts, e):
    raw = facts[e.removeprefix('~')]
    return {(v, u) for u, v in raw} if e.startswith('~') else {tuple(p) for p in raw}


def traces(facts, path, b, start=0):
    """Ground proofs of every endpoint with the intermediate objects retained."""
    rows = [(start,)]
    for edge in path:
        tab = pairs(facts, edge)
        b.check(1 + len(rows) * (1 + len(tab)))
        rows = [xs + (v,) for xs in rows for u, v in sorted(tab) if xs[-1] == u]
    return rows


def respects(m, world, scope, b):
    """Replay the constraints without symbolic formulas or implicit nonempty sorts."""
    n, facts = world['counts'], world['facts']
    require(n.keys() == m['types'].keys() and facts.keys() == m['links'].keys(), '样例类型或关系缺失')
    require(all(type(k) is int and 0 <= k <= scope for k in n.values()) and n[m['task']['from']], '样例数量不在范围内')
    for key, r in m['links'].items():
        raw = facts[key]
        b.check(1 + len(raw))
        require(len(raw) == len(pairs(facts, key)), '样例有重复关系')
        for var, side in ((key, 'out'), ('~' + key, 'back')):
            src, dst = ends(m, var)
            all_pairs = pairs(facts, var)
            require(all(type(x) is type(y) is int and 0 <= x < n[src] and 0 <= y < n[dst] for x, y in all_pairs),
                    '样例下标越界')
            mode = r.get(side, 'set')
            for x in range(n[src]):
                count = sum(u == x for u, _ in all_pairs)
                require(mode == 'set' or mode == 'some' and count or mode == 'one' and count == 1 or
                        mode == 'lone' and count <= 1, '违反数量限制 ' + var)
    for law in m.get('laws', []):
        b.check()
        l, r = law['left'], law['right']
        for i in range(n[ends(m, l[0])[0]]):
            a, c = ({p[-1] for p in traces(facts, path, b, i)} for path in (l, r))
            require({'equal': a == c, 'subset': a <= c, 'disjoint': not a & c}[law['op']], '样例不满足约束')
    return True
