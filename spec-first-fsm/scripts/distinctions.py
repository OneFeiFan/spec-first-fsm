"""Identify observable distinctions lost by a proposed record, on finite examples."""
from itertools import combinations

from spec_only import keys, label, require


def _features(rows, domains):
    # Attribute values are opaque. Only compare roles in an explicitly shared domain.
    first = rows[0]['facts']
    require(isinstance(first, dict) and all(map(label, first)), '需要可读的观察项')
    require(isinstance(domains, dict) and domains.keys() <= first.keys()
            and all(map(label, domains.values())), '只给已列的观察项标同一类')
    for row in rows:
        keys(row, 'id record facts result')
        require(all(label(row[k]) for k in ('id', 'record', 'result')), '每个现场要写编号、原记录和业务结果')
        data = row['facts']
        require(isinstance(data, dict) and data.keys() == first.keys() and all(map(label, data.values())),
                '每个现场的观察项应齐全且同名，不得用缺失值制造差异')
    require(len(first) <= 12, '观察项过多，请缩小场景')
    names = sorted(first)
    columns = [dict(read=[k], values=[r['facts'][k] for r in rows]) for k in names]
    for a, b in combinations(sorted(domains), 2):
        if domains[a] == domains[b]:
            columns.append(dict(same=[a, b], values=[r['facts'][a] == r['facts'][b] for r in rows]))
    return columns


def _minimal_sets(edges):
    # An extra key must hit every pair the old record cannot separate.
    covers = {frozenset()}
    for edge in sorted(set(edges), key=lambda e: (len(e), sorted(e))):
        if not edge:
            return []
        candidates = set()
        for old in covers:
            if old & edge:
                candidates.add(old)
            else:
                candidates.update(old | {key} for key in edge)
        kept = []
        for candidate in sorted(candidates, key=lambda x: (len(x), sorted(x))):
            if not any(other <= candidate for other in kept):
                kept.append(candidate)
        covers = kept
    return [sorted(c) for c in covers]


def derive(table):
    """Infer inclusion-minimal keys. The desired outcomes themselves remain hypotheses."""
    keys(table, 'rows', 'domains')
    rows = table['rows']
    require(isinstance(rows, list) and 2 <= len(rows) <= 32 and all(isinstance(r, dict) for r in rows),
            '一次比较 2 到 32 个现场')
    columns = _features(rows, table.get('domains', {}))
    require(len({r['id'] for r in rows}) == len(rows), '现场编号重复')
    require(len(columns) <= 12, '含同类角色相等关系最多 12 项，请缩小场景')
    conflicts, edges = [], []
    for i, j in combinations(range(len(rows)), 2):
        a, b = rows[i], rows[j]
        if a['record'] != b['record'] or a['result'] == b['result']:
            continue
        delta = [k for k, col in enumerate(columns) if col['values'][i] != col['values'][j]]
        conflicts.append(dict(pair=[a['id'], b['id']], record=a['record'],
                              results=[a['result'], b['result']], distinguish=delta))
        edges.append(frozenset(delta))
    conflicts.sort(key=lambda c: (len(c['distinguish']), c['pair']))
    result = dict(assumed=True, columns=columns, collisions=conflicts, extra_keys=[])
    if not conflicts:
        return dict(result, status='no_collision', note='这些现场尚不要求分开，不能证明原记录充分。')
    if not all(edges):
        return dict(result, status='missing', note='有一对现场连所有观察项都相同。换一个观察角度，或核实结果真要不同吗？')
    return dict(result, status='split', extra_keys=_minimal_sets(edges),
                note='这些是样例中足以区分结果的极小组合。先问结果真要不同吗？不必把候选字段都存起来。')


def _project(record, facts, columns, key):
    values = []
    for index in key:
        col = columns[index]
        if 'read' in col:
            values.append(facts[col['read'][0]])
        else:
            a, b = col['same']
            values.append(facts[a] == facts[b])
    return (record, *values)


def discriminate(table, result):
    """Try one-coordinate changes. Never extrapolate an unseen result per key."""
    from hypothesis_space import analyze
    if result['status'] != 'split' or len(result['extra_keys']) < 2:
        return dict(status='review', reason='没有两套可比较的极小解释。')
    rows, columns = table['rows'], result['columns']
    candidates = result['extra_keys']
    if len(candidates) > 96:
        return dict(status='unknown', reason='极小解释超过 96 种，请缩小现场。')
    lookups = {}
    for n, key in enumerate(candidates):
        lookups[f'K{n}'] = {_project(r['record'], r['facts'], columns, key): r['result'] for r in rows}
    options = {f: sorted({r['facts'][f] for r in rows}) for f in sorted(rows[0]['facts'])}
    seen, scenes, gaps = set(), {}, 0
    predictions = {name: {} for name in lookups}
    for row in rows:
        for field, values in options.items():
            for val in values:
                if val == row['facts'][field]:
                    continue
                facts = {**row['facts'], field: val}
                event = (row['record'], tuple(sorted(facts.items())))
                if event in seen:
                    continue
                seen.add(event)
                if len(seen) * len(candidates) > 30000:
                    return dict(status='unknown', reason='单项替换预算用完，不能据此排除其他解释。')
                effects = {name: lookup.get(_project(row['record'], facts, columns, key))
                           for (name, lookup), key in zip(lookups.items(), candidates)}
                if None in effects.values():
                    gaps += 1
                    continue
                if len(set(effects.values())) == 1:
                    continue
                code = f'V{len(scenes)+1}'
                scenes[code] = dict(start=row['id'], change={field: val}, record=row['record'],
                                    facts=facts, predicted=effects, reachable='unverified')
                for name, answer in effects.items():
                    predictions[name][code] = answer
    if not scenes:
        return dict(status='review', missing_predictions=gaps, reason='单项替换未找到全部解释都有依据又不同意的现场。')
    worlds = {name: dict(answers=values, effects=values) for name, values in predictions.items()}
    return dict(**analyze(worlds), scenes=scenes, missing_predictions=gaps,
                assumptions='只在同一原记录内复用样例结果。须核实换过的现场可发生、各项真能单独改变。')

