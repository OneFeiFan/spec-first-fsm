"""Find minimal external commitments needed for a normal first delivery.

Facts are reusable, rules only add facts, explanations are minimal sets of
unconfirmed starting conditions. No business event or authorization is inferred.
"""
from itertools import combinations

from spec_only import keys, label, require


def closure(start, steps):
    """Least fixed point, with one acyclic derivation for every obtained fact."""
    facts = dict.fromkeys(start)
    while True:
        count = len(facts)
        for i, row in enumerate(steps, 1):
            if row['gives'] not in facts and all(k in facts for k in row['needs']):
                facts[row['gives']] = i
        if count == len(facts):
            return facts


def proof(goal, facts, steps):
    needed, used = [goal], set()
    while needed:
        i = facts[needed.pop()]
        if i and i not in used:
            used.add(i)
            needed.extend(steps[i - 1]['needs'])
    return [i for i in facts.values() if i in used]


def _strings(names):
    return isinstance(names, list) and all(map(label, names)) and len(set(names)) == len(names)


def infer(source, model):
    keys(model, 'anchor goal available offers steps')
    anchor, goal, have, offers, steps = (model[k] for k in ('anchor','goal','available','offers','steps'))
    require(label(anchor) and anchor in source and label(goal), '请指出原话片段和首次交付要得到的结果')
    require(_strings(have) and _strings(offers) and not set(have).intersection(offers)
            and goal not in offers, '现有和待核实的起点必须分开，不能直接假设已经交付')
    require(len(offers) <= 8 and isinstance(steps, list) and len(steps) <= 24,
            '只检查一个结果，最多八项外部前提和二十四种取得办法')
    for step in steps:
        keys(step, 'needs gives')
        require(_strings(step['needs']) and step['needs'] and label(step['gives']),
                '每种取得办法需要明确依据和一个结果')
    report = dict(anchor=anchor, goal=goal, assumed=True, explanations=[],
                  note='这里只检查已列出的正向依赖。没有验证可取用性、权限、互斥、时序或数据质量。')
    upper = closure(have + offers, steps)
    if goal not in upper:
        # Work back through only unsupported prerequisites. A cycle without
        # an external source remains unsupported even when every offer holds.
        blocked = {goal}
        for _ in range(len(steps)):
            before = len(blocked)
            blocked.update(k for s in steps if s['gives'] in blocked
                           for k in s['needs'] if k not in upper)
            if before == len(blocked):
                break
        heads = {s['gives'] for s in steps}
        return dict(report, status='missing', missing=sorted(blocked-heads), blocked=sorted(blocked),
                    reason='即使把所有候选起点给齐仍走不通，请核对缺少的来源或相互依赖。')
    choices = []
    for size in range(len(offers) + 1):
        for subset in combinations(offers, size):
            demand = set(subset)
            if any(s <= demand for s in choices):
                continue
            facts = closure([*have, *subset], steps)
            if goal in facts:
                choices.append(demand)
                report['explanations'].append(dict(needs=list(subset), steps=proof(goal, facts, steps)))
    if not choices[0]:
        return dict(report, status='covered', reason='单凭列出的现有起点已经有一条路，不必强加外部前提。')
    must = set.intersection(*choices)
    return dict(report, status='ask', common=sorted(must),
                reason='在已列条件中，每一组都能单独办成，再少任一项就不能靠该组办成。先确认哪种起点实际可得。')


def describe(out):
    lines = [out['reason']]
    if out['status'] == 'missing':
        lines.append('尚无法得到「' + '、'.join(out['blocked']) + '」。')
    if out['status'] == 'ask':
        if out['common']:
            lines.append('各条路都需要「' + '、'.join(out['common']) + '」。')
        for option in out['explanations'][:3]:
            lines.append('假设能取得「' + '、'.join(option['needs']) + f"」，可按步骤 {option['steps']} 得到「{out['goal']}」。")
        if len(out['explanations']) > 3:
            lines.append('还有其他起点组合，见完整报告。')
    return lines
