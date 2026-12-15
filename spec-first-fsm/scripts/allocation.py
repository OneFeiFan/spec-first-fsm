"""Check simultaneous one-person assignments and distinguish assignment from exclusive holds."""
import argparse
from collections import deque
from itertools import combinations
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from learn_rules import check_quote, modules
from premises import Budget, Limit
from reply_review import _explicit_hold
from spec_only import digest, keys, label, require


def name(value):
    return label(value) and len(value) <= 64 and value == value.strip() and value.isprintable()


def validate(m, budget):
    keys(m, 'source promise', 'case probe policy')
    source = m['source']
    require(label(source) and len(source) <= 8192, '需要不超过 8192 字的原话')

    def anchor(row, given=False):
        q = row['quote']
        require(label(q) and q in source, '需引用连续原话')
        if given:
            check_quote(source, q, budget)

    promise = m['promise']
    keys(promise, 'say quote basis')
    require(label(promise['say']) and promise['basis'] in ('given', 'proposed'), '请说明承诺和依据')
    anchor(promise, promise['basis'] == 'given')
    if 'policy' in m:
        p = m['policy']
        keys(p, 'value quote')
        require(p['value'] in ('assigned', 'all', 'defer'), '未知占用口径')
        anchor(p, p['value'] != 'defer')
        if p['value'] == 'defer':
            require(_explicit_hold({'source': {'original': source}}, [dict(turn='source', quote=p['quote'])]),
                    '不能把未选或猜测写为明确暂缓')
    require(('probe' in m) != ('case' in m), '要么构造假设，要么核对一份完整名单')
    if 'probe' in m:
        probe = m['probe']
        keys(probe, 'items quote')
        anchor(probe)
        items = probe['items']
        require(isinstance(items, list) and len(items) == 2 and all(map(name, items))
                and items[0] != items[1], '推演要有两项不同需求')
        return
    case = m['case']
    keys(case, 'quote basis choices')
    require(case['basis'] in ('given', 'assumed'), '注明名单是否为假设')
    anchor(case, case['basis'] == 'given')
    choices = case['choices']
    require(isinstance(choices, dict) and 1 <= len(choices) <= 128, '需要 1 到 128 项同档需求')
    people = set()
    for item, options in choices.items():
        require(name(item) and isinstance(options, list) and len(options) <= 128
                and all(map(name, options)) and len(options) == len(set(options)), '项目或候选名单有误')
        budget.check(1 + len(options))
        people.update(options)
    require(len(people) <= 128, '候选人总数不能超过 128')


def verify(choices, evidence):
    """Check matching size and the exact neighborhood directly, without replaying the search."""
    keys(evidence, 'assignment hall')
    assignment, hall = evidence['assignment'], evidence['hall']
    require(isinstance(assignment, dict)
            and all(k in choices and v in choices[k] for k, v in assignment.items())
            and len(set(assignment.values())) == len(assignment), '分配重复或超出名单')
    if hall is None:
        require(assignment.keys() == choices.keys(), '安排未覆盖整批')
        return
    keys(hall, 'items people missing')
    items = hall['items']
    require(isinstance(items, list) and items == sorted(set(items)) and set(items) <= choices.keys(),
            '缺口涉及的项目无效')
    people = sorted({p for k in items for p in choices[k]})
    missing = len(items) - len(people)
    require(hall['people'] == people and type(hall['missing']) is int
            and 0 < missing == hall['missing'] == len(choices) - len(assignment),
            '缺口必须计入全部候选，且与分配中空缺数一致')


def match(choices, budget):
    """Start at all free items. A failed search also certifies the exact shortfall."""
    assignment, owner = {}, {}
    hall = None
    while len(assignment) < len(choices):
        budget.check(len(choices))
        queue = deque(k for k in choices if k not in assignment)
        reached = set(queue)
        parent = {}
        free = None
        while queue and free is None:
            item = queue.popleft()
            for person in choices[item]:
                budget.check()
                if person in parent:
                    continue
                parent[person] = item
                if person not in owner:
                    free = person
                    break
                other = owner[person]
                if other not in reached:
                    reached.add(other)
                    queue.append(other)
        if free is None:
            hall = dict(items=sorted(reached), people=sorted(parent), missing=len(reached) - len(parent))
            break
        # Reassign along the path, including the previously matched items.
        while free is not None:
            budget.check()
            item = parent[free]
            former = assignment.get(item)
            assignment[item] = free
            owner[free] = item
            free = former
    result = dict(assignment=dict(sorted(assignment.items())), hall=hall)
    budget.check(len(choices) + sum(map(len, choices.values())))
    verify(choices, result)
    return result


def assess(choices, policy, budget):
    graph = {k: sorted(choices[k]) for k in sorted(choices)}
    result = match(graph, budget)
    possible = result['hall'] is None
    answers = {}
    conflict = None
    if policy != 'all':
        answers['assigned'] = possible
    if policy != 'assigned':
        # All candidates must independently keep this slot free for this item alone.
        held = {}
        if possible:
            for item, people in graph.items():
                for person in people:
                    budget.check()
                    if person in held:
                        conflict = dict(person=person, items=[held[person], item])
                        break
                    held[person] = item
                if conflict:
                    break
        answers['all'] = possible and conflict is None
    kind = 'given' if policy else ('ask' if len(set(answers.values())) > 1 else 'same')
    return dict(status='conditional' if any(answers.values()) else 'blocked', kind=kind,
                feasible=answers, matching=result, conflict=conflict)


def solve(m, budget):
    validate(m, budget)
    policy = m.get('policy', {}).get('value')
    base = dict(input=digest(m), promise=m['promise'], policy=m.get('policy'), adopted=False, frozen=False,
                scope='同一时段各项各需一人，每人至多承担一项，名单完整且固定。',
                all_requires='即使没有被选中，每位候选人也必须为该项独占这段时间。')
    if policy == 'defer' or (policy and 'probe' in m):
        return dict(base, status='conditional', kind='deferred' if policy == 'defer' else 'given')
    if 'case' in m:
        case = m['case']
        return dict(base, case=case, **assess(case['choices'], policy, budget))
    # No observed lists. Try the smallest nonempty two-by-two graphs first.
    items = m['probe']['items']
    edges = [(k, p) for k in reversed(items) for p in ('甲', '乙')]
    for size in range(2, 5):
        for selected in combinations(edges, size):
            budget.check()
            choices = {k: [p for i, p in selected if i == k] for k in items}
            if all(choices.values()):
                result = assess(choices, None, budget)
                if result['kind'] == 'ask':
                    case = dict(quote=m['probe']['quote'], basis='assumed', choices=choices)
                    return dict(base, case=case, **result)
    raise ValueError('没有找到可区分的两项假设')


def page(r):
    if r['status'] == 'unknown':
        return '# 暂未算完\n\n' + r['reason'] + '。不能据此判定能否排下。\n'
    if r['kind'] == 'deferred':
        return '# 已暂缓\n\n保留原话“' + r['policy']['quote'] + '”。本轮不再比较留档的做法。\n'
    if 'case' not in r:
        return '# 口径已有依据\n\n“' + r['policy']['quote'] + '”。没有具体名单，不另造例子追问。\n'
    case, match_result = r['case'], r['matching']
    lines = ['# 同一时段能否排下', '']
    if r['kind'] == 'given':
        lines += ['沿用这条规定“' + r['policy']['quote'] + '”。', '']
    intro = '假如' if case['basis'] == 'assumed' or r['promise']['basis'] == 'proposed' else '按所列条件，'
    lines += [intro + '下面各项排在同一时段，每项都要安排一人。同一人只能承担一项。', '']
    for k, people in case['choices'].items():
        lines.append('- ' + k + ('可选' + '、'.join(people) if people else '没有候选人') + '。')
    lines.append('')
    hall = match_result['hall']
    if hall:
        count = len(hall['items'])
        people = '、'.join(hall['people']) or '无人可选'
        lines.append('这批排不下。' + '、'.join(hall['items']) + f'共 {count} 项，合起来只有 '
                     + str(len(hall['people'])) + ' 位候选人（' + people + f'），至少有 {hall["missing"]} 项无人承担。')
        if r['feasible'].get('assigned') is False:
            lines.append(f'即使只给定下来的人留档，整批最多能排 {len(match_result["assignment"])} 项。')
    else:
        plan = '，'.join(k + '由' + p + '负责' for k, p in match_result['assignment'].items())
        if r['kind'] == 'ask':
            lines += ['**这批能同时排吗？**', '', '只给定下来的人留档，就能排。' + plan + '。', '']
        conflict = r['conflict']
        if conflict:
            items = '和'.join(conflict['items'])
            lines.append('如果名单上每个人都得专为那一项留档，即使没选中也要留，'
                         + conflict['person'] + '就得同时为' + items + '留档，这批排不下。')
        else:
            lines.append('这批可以同时排。例如，' + plan + '。')
        if r['kind'] == 'ask':
            lines += ['', '也可以另定做法，或先不决定。']
    return '\n'.join(lines + [''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--work', type=int, default=600000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        require(args.work > 0 and 0 < args.ms <= 600000, '工作预算须为正，时间限为 1 到 600000 毫秒')
        require(args.input.stat().st_size <= 2 ** 20, '输入文件不能超过 1 MiB')
        model = read(args.input)
        budget = Budget(args.work, args.ms)
        try:
            result = solve(model, budget)
        except Limit as exc:
            result = dict(status='unknown', reason=str(exc), input=digest(model), adopted=False, frozen=False)
        result.update(stats=budget.stats(), format='allocation-1', modules=modules('allocation'))
        result['seal'] = digest(result)
        content = page(result)
        args.out.mkdir(exist_ok=False, parents=True)
        for key, obj in (('input', model), ('allocation', result)):
            (args.out / (key + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                   encoding='utf8')
        (args.out / 'scene.md').write_text(content, encoding='utf8')
        print(result['status'], result.get('kind', ''))
        return {'conditional': 0, 'blocked': 1, 'unknown': 3}[result['status']]
    except (ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as exc:
        print('名单、来源或范围有误', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
