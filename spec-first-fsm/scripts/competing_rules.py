"""Find same-input conflicts without treating every pair of actions as exclusive."""
from itertools import combinations

from spec_only import keys, label, require


def infer(source, data):
    keys(data, 'anchor rules exclusive', 'settled')
    anchor, rules = data['anchor'], data['rules']
    require(label(anchor) and anchor in source, '请引用发生竞争的原话')
    require(isinstance(rules, dict) and 2 <= len(rules) <= 32, '需要二到三十二条候选规则')
    for name, rule in rules.items():
        require(label(name) and isinstance(rule, dict), '需要动作名和条件')
        keys(rule, 'quote when outcome')
        require(label(rule['quote']) and rule['quote'] in source and label(rule['outcome']),
                '每条规则都要给出原话片段和具体后果')
        guard = rule['when']
        require(isinstance(guard, dict) and all(label(k) and label(v) for k,v in guard.items()),
                '条件只接受同一字段取一个明确的值')

    def pairs(rows):
        require(isinstance(rows, list), '请逐对声明')
        result = set()
        for pair in rows:
            require(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
                    and all(label(k) and k in rules for k in pair), '需要两个不同的已列动作')
            key = frozenset(pair)
            require(key not in result, '同一对动作只列一次')
            result.add(key)
        return result

    exclusive = pairs(data['exclusive'])
    settled = pairs(data.get('settled', []))
    require(settled <= exclusive, '已决定的先后应对应声明过的互斥对')
    proposals, skipped = [], []
    for a, b in combinations(rules, 2):
        pair = frozenset((a,b))
        if pair not in exclusive:
            continue
        left, right = rules[a], rules[b]
        x, y = left['when'], right['when']
        mismatch = sorted(k for k in x.keys() & y.keys() if x[k] != y[k])
        if mismatch or pair in settled or left['outcome'] == right['outcome']:
            reason = '同一条件取值冲突' if mismatch else ('已有裁决' if pair in settled else '已列后果相同')
            skipped.append(dict(pair=[a,b], reason=reason, fields=mismatch))
            continue
        facts = dict(sorted((x | y).items()))
        proposals.append(dict(pair=[a,b], facts=facts,
            first_match=[dict(order=[a,b], result=left['outcome']),
                         dict(order=[b,a], result=right['outcome'])],
            decision=f'两件事都还没开始，若此时既能{a}又能{b}，只能先办一件时该怎么办？'))
    proposals.sort(key=lambda row: (len(row['facts']), row['pair']))
    return dict(status='ask' if proposals else 'review', anchor=anchor, assumed=True,
                proposals=proposals, skipped=skipped,
                note='只比较已列互斥对，假设条件都是同一时刻的等值约束。先核实组合可达、没有其他裁决，不能用检查顺序定规则。')


def describe(report):
    lines = [report['note']]
    if report['proposals']:
        item = report['proposals'][0]
        facts = '、'.join(f'{k}为{v}' for k,v in item['facts'].items())
        if facts:
            lines.append('候选现场为' + facts + '。')
        lines.append(item['decision'])
        for alternative in item['first_match']:
            lines.append(f"假设按先检查到的办理，先检查「{alternative['order'][0]}」会得到「{alternative['result']}」。")
    return lines
