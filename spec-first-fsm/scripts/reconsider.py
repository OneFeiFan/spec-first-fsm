"""Question assumed outcomes by dropping one observation from a particular key."""
from collections import Counter, defaultdict
from itertools import combinations, islice, product

from distinctions import _project
from hypothesis_space import analyze
from spec_only import label, require


def _check(rows, columns, key, drop, protected):
    remaining = [i for i in key if i != drop]
    groups = defaultdict(list)
    for row in rows:
        groups[_project(row['record'], row['facts'], columns, remaining)].append(row)

    choices, conflicts = [], []
    for group in groups.values():
        counts = Counter(r['result'] for r in group)
        if len(counts) == 1:
            continue
        fixed = [r for r in group if r['id'] in protected]
        for a, b in combinations(fixed, 2):
            if a['result'] != b['result']:
                conflicts.append(dict(pair=[a['id'], b['id']], results=[a['result'], b['result']]))
        # A group must keep its fixed answer, or can keep any most frequent answer.
        best = max(counts.values())
        targets = [fixed[0]['result']] if fixed else sorted(v for v, n in counts.items() if n == best)
        choices.append((group, targets))

    check = dict(key=list(key), drop=drop, remaining=remaining, minimum=None,
                 alternatives=[], conflicts=conflicts)
    if conflicts:
        return check

    # Groups partition the rows. Combining their minima is exact even when
    # there are more tied solutions than the two witnesses we report.
    for answers in islice(product(*(targets for _, targets in choices)), 2):
        changes = [dict(id=r['id'], before=r['result'], after=answer)
                   for (group, _), answer in zip(choices, answers)
                   for r in group if r['result'] != answer]
        check['alternatives'].append(dict(changes=changes))
    check['minimum'] = len(check['alternatives'][0]['changes'])
    return check


def challenge(table, result, protected=()):
    """Use the original table and its derive() result. Indices refer to result['columns']."""
    rows = sorted(table['rows'], key=lambda r: r['id'])
    require(isinstance(protected, (list, tuple)) and all(map(label, protected))
            and set(protected) <= {r['id'] for r in rows}, '保护列表只能包含已列的现场编号')
    protected = set(protected)
    checks = [_check(rows, result['columns'], key, drop, protected)
              for key in result['extra_keys'] for drop in key]
    note = ('每次只从当前极小组合去掉一项，保留原记录和其余项。'
            '只在分不出的同组现场中复用结果，最多列两种并列的最少改动。'
            '行数只衡量改动大小。所有结果仍是假设，保护仅限制改写。'
            '不能据此判定某项在所有组合中都必要、推断因果、确立业务规则或授权。')
    if not checks:
        note = '当前没有可逐项检查的极小组合。所有结果仍是假设。'
    return dict(status='challenge' if checks else 'review', assumed=True, note=note,
                checks=checks, interview=_interview(rows, checks))


def _interview(rows, checks):
    """Ask for one outcome that separates the original and least-change alternatives."""
    original = {r['id']: r['result'] for r in rows}
    versions = {'draft': original}
    for i, check in enumerate(checks):
        for j, alternative in enumerate(check['alternatives']):
            row = {**original, **{c['id']:c['after'] for c in alternative['changes']}}
            if row not in versions.values():
                versions[f'check{i}.{j}'] = row
                if len(versions) > 96:
                    return dict(status='unknown', ranked=[], reason='不同反例过多，请缩小样例。')
    worlds = {k:dict(answers=v, effects=v) for k,v in versions.items()}
    return analyze(worlds)

