"""Compare the scope of a one-event promise with the records visible at a check."""
from itertools import combinations

from distinctions import derive
from hypothesis_space import analyze
from spec_only import canonical, keys, label, require


# These are statements about the prefix only. They confer no permission or deadline.
OUTCOMES = {
    'at_most_once': ('尚未达到一次上限', '已达到一次上限'),
    'exactly_once': ('尚欠一次', '已满足恰好一次，不能再增加次数'),
    'at_least_once': ('尚未满足至少一次', '已满足至少一次'),
}


def _scenes(current, roles, visible):
    # Compare no event with one event, then change only one role of that event.
    changes = {k: v[1] for k, v in roles.items() if len(v) == 2}
    variants = {'none': None, 'same': current}
    variants.update({f'other_{k}': {**current, k: v} for k, v in changes.items()})
    scenes = {}
    for name, previous in variants.items():
        change = {k: v for k, v in (previous or {}).items() if v != current[k]}
        # A visible event exposes the full record. Do not merge unlike records.
        seen = previous is not None and change.keys().isdisjoint(visible)
        facts = {'有前次记录': '有' if previous is not None else '无'}
        facts.update({f'有「{k}」不同的前次记录': '有' if k in change else '无' for k in changes})
        scenes[name] = dict(previous=previous, change=change, facts=facts,
                            record=canonical([previous] if seen else []), reachable='unverified')
    return scenes


def _world(by, vary, scenes, outcomes):
    effects, rows = {}, []
    for name, scene in scenes.items():
        counted = scene['previous'] is not None and scene['change'].keys().isdisjoint(by)
        effects[name] = outcomes[int(counted)]
        rows.append(dict(id=name, record=scene['record'], facts=scene['facts'], result=effects[name]))
    answers = {k: '分开计' if k in by else '合并计' for k in vary}
    return dict(by=sorted(by), answers=answers, effects=effects, distinctions=derive(dict(rows=rows)))


def _describe(event):
    return '、'.join(f'{k}为{v}' for k, v in event.items())


def _summary(report):
    worlds, scenes, space = report['worlds'], report['scenes'], report['space']
    action = report['action']
    lead = f"暂按本次{_describe(report['current'])}核对「{action}」。"

    def history(name):
        item = scenes[name]['previous']
        return f'先前有一次（{_describe(item)}）' if item else '先前没有发生过'

    if space['status'] == 'ask':
        choice = space['ranked'][0]
        role = choice['question']
        scene = choice['differences'][0]
        left, right = (worlds[name] for name in choice['pair'])
        return 'ask', (lead + f'{history(scene)}，与本次只差「{role}」。'
                       f"按「{role}」{left['answers'][role]}，{left['effects'][scene]}。"
                       f"{right['answers'][role]}，{right['effects'][scene]}。")
    if space['status'] != 'review':
        return space['status'], space['reason']
    world = worlds[space['active'][0]]
    conflicts = world['distinctions']['collisions']
    if conflicts:
        a, b = conflicts[0]['pair']
        return 'split', (lead + f"按所列观察范围，两次都查不到旧记录。{history(a)}，{world['effects'][a]}。"
                         f"{history(b)}，{world['effects'][b]}。须核实现场能否发生，以及是否另有区分依据。")
    return 'review', lead + '这些经历未出现可见记录相同却计数结论不同的情况，不能据此保证其他情形。'


def infer(source, spec):
    """Infer prefix effects from assistant annotations, never from expected results.

    Each role gives a current value and optionally one alternative for a previous
    event. 'by' names the fixed counting keys. 'vary' names undecided keys.
    'visible' filters previous records by equality on the listed keys.
    """
    keys(spec, 'anchor action roles', 'promise by visible vary')
    anchor, action, roles = spec['anchor'], spec['action'], spec['roles']
    require(label(source) and label(anchor) and anchor in source, '须逐字引用原话')
    require(label(action) and action in anchor, '动作须出自所引原话')
    require(isinstance(roles, dict) and roles and all(map(label, roles)), '须列出本次办理涉及的角色')
    for role, values in roles.items():
        require(isinstance(values, list) and 1 <= len(values) <= 2 and all(map(label, values))
                and len(set(values)) == len(values), f'「{role}」须给本次取值，可另给一个不同的前次取值')
    promise, visible, by, vary = (spec.get('promise'), spec.get('visible'),
                                  spec.get('by'), spec.get('vary', []))
    require(promise is None or label(promise) and promise in OUTCOMES, '未识别的次数约定')
    for field, names in [('by', by), ('visible', visible), ('vary', vary)]:
        require(names is None or isinstance(names, list) and all(label(k) and k in roles for k in names)
                and len(names) == len(set(names)), f'{field} 须引用已列角色，不能重复')
    require(not set(by or []).intersection(vary or []), '同一角色不能既已确定又待定')
    current = {k: roles[k][0] for k in sorted(roles)}
    report = dict(anchor=anchor, action=action, promise=promise, current=current, visible=visible,
                  by=by, vary=vary, assumed=True, adopted=False, scenes={}, worlds={}, space=None)
    if None in (promise, visible, by, vary):
        return dict(report, status='unknown', note='次数约定、计数范围或可见范围未知，不能把未知当作查不到。')
    missing = sorted(k for k in vary if len(roles[k]) < 2)
    if missing:
        return dict(report, status='unknown', note=f"待比较的「{'、'.join(missing)}」缺少第二个取值，无法单独改变。")
    if len(vary) > 6 or sum(len(v) == 2 for v in roles.values()) > 11:
        return dict(report, status='unknown', note='一次最多比较 6 个待定角色、11 个可换值的角色。')
    report['scenes'] = _scenes(current, roles, visible)
    worlds = report['worlds']
    for size in range(len(vary) + 1):
        for added in combinations(sorted(vary), size):
            worlds[f'W{len(worlds)}'] = _world(set(by).union(added), vary, report['scenes'], OUTCOMES[promise])
    report['space'] = analyze(worlds)
    report['status'], report['note'] = _summary(report)
    return report
