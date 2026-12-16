"""Check which outcomes one can change independently in a proposed contrast."""
from itertools import combinations, product

from hypothesis_space import analyze
from spec_only import keys, label, require


def _matches(row, partial):
    return partial.items() <= row.items()


def separate(source, spec):
    """Cross only declared outcomes of one scene. All feasible combinations are conjectures."""
    keys(spec, 'anchor scene left right', 'exclude')
    anchor, scene = spec['anchor'], spec['scene']
    require(label(anchor) and anchor in source and label(scene), '对照要有同一现场和原话线索')
    left, right = spec['left'], spec['right']
    require(isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys()
            and 1 <= len(left) <= 6 and all(map(label,left)), '逐列对应 1 到 6 个可观察结果')
    require(all(label(r[k]) for r in [left,right] for k in left), '每项结果需要说清实际后果')
    forbidden = spec.get('exclude', [])
    require(isinstance(forbidden, list), '完整或局部的排除项需要列表')
    for constraint in forbidden:
        keys(constraint, 'when quote')
        block = constraint['when']
        require(isinstance(block, dict) and block and block.keys() <= left.keys()
                and all(v in (left[k],right[k]) for k,v in block.items())
                and label(constraint['quote']) and constraint['quote'] in source,
                '排除项须来自对照的取值，并引述原话')
    variants, invalid = {}, []
    varying = [k for k in left if left[k] != right[k]]
    for values in product((False, True), repeat=len(varying)):
        row = dict(left)
        for k, flag in zip(varying,values):
            if flag:
                row[k] = right[k]
        name = ''.join(str(int(v)) for v in values) or 'same'
        if any(_matches(row, c['when']) for c in forbidden):
            if row == left or row == right:
                invalid.append(name)
            continue
        variants[name] = row
    result = dict(anchor=anchor, scene=scene, assumed=True, adopted=False, changed=varying,
                  variants=variants, invalid=invalid, pairs={}, coupled=[])
    if invalid:
        return dict(result, status='conflict', note='原先的处理至少有一边违反排除项，先核实引文，不从另一边得出定案。')
    if len(varying) < 2:
        return dict(result, status='review', note='已标的结果至多一项变化，仍应检查每个描述中是否藏着其他决定。')
    by_change = {}
    for a,b in combinations(variants,2):
        diff = tuple(k for k in varying if variants[a][k] != variants[b][k])
        by_change.setdefault(diff,[a,b])
    singles = {diff[0]:pair for diff,pair in by_change.items() if len(diff)==1}
    for key in varying:
        if key not in singles:
            result['coupled'].append(key)
            continue
        a,b = singles[key]
        result['pairs'][key] = dict(ids=[a,b], fixed={k:v for k,v in variants[a].items() if k!=key},
                                    alternatives=[variants[a][key],variants[b][key]])
    if not singles:
        return dict(result, status='linked', note='在当前限制内无法只改变一项，先检查绑定的依据及遗漏的中间处理。')
    # Non-separable outcomes are not eligible questions.
    worlds = {name:dict(answers={k:row[k] for k in singles}, effects=row) for name,row in variants.items()}
    result['space'] = analyze(worlds)
    first = next(iter(singles))
    pair = result['pairs'][first]
    fixed = '、'.join(pair['fixed'].values())
    a,b = pair['alternatives']
    return dict(result, status='split', note=f'同一现场「{scene}」。假设都按「{fixed}」办，只让「{first}」在「{a}」与「{b}」之间变化。'
                '先核实组合能否成立，再选一个决定问。')
