"""Which business verdicts would require knowing more than the current records?"""
from itertools import product
import re

from analogies import hold_for_review
from distinctions import derive
from hypothesis_space import analyze
from spec_only import keys, label, require

# Locate a possible verdict. No hit is accepted as a business fact.
_VERDICT = re.compile(r'能不能|能否|是不是|是否|可不可以|判断|对比|比对|查出|查到|找出|分辨|识别|判定|辨认|筛出|疑似|合不合|达标|符合|异常|有没有|哪些|哪几|可用|算不算|需不需要')
_CAUTION = re.compile(r'暂缓|先不|不用|[别不]再|无需|暂不|已经明确|禁止|拒绝|别[问提]|不需要|不考虑|不得')
_RELATIONS = {'any': '有一条支持即可', 'all': '各项都须支持'}
_UNSEEN = '没看见'
_ZERO = '不支持'
_ONE = '支持'


def locate(clauses):
    if hold_for_review(clauses) or any(_CAUTION.search(unit['quote']) for unit in clauses.values()):
        return None
    for source, row in clauses.items():
        match = _VERDICT.search(row['quote'])
        if match:
            return dict(source=source, signal=match[0], quote=row['quote'])
    return None


def _truth(values, op):
    return _ONE if op(v == _ONE for v in values) else _ZERO


def _possible(observations, op):
    domains = [(_ZERO, _ONE) if x == _UNSEEN else (x,) for x in observations]
    return {_truth(values, op) for values in product(*domains)}


def infer(source, spec):
    """Compare one or two possible grounds with partial observation on each.

    A missing observation may be positive or negative. A source can be
    individually certified complete, in which case absence means negative.
    """
    keys(spec, 'anchor grounds', 'meaning closed')
    anchor, grounds = spec['anchor'], spec['grounds']
    require(label(anchor) and anchor in source, '判断需要能逐字找到的原话')
    require(isinstance(grounds, list) and 1 <= len(grounds) <= 2 and all(map(label, grounds))
            and len(set(grounds)) == len(grounds), '请区分一项或两项判断依据')
    closed = spec.get('closed', [])
    require(isinstance(closed, list) and all(label(g) and g in grounds for g in closed)
            and len(closed) == len(set(closed)), '只有已列出的依据可以假设记录完备')
    meaning = spec.get('meaning')
    require(meaning in (None, 'any','all'), '未识别依据之间的关系')
    operations = {k: v for k,v in [('any', any), ('all', all)] if meaning is None or k == meaning}
    worlds, sketches, visible = {}, {}, {}
    for observations in product((_ONE, _ZERO, _UNSEEN), repeat=len(grounds)):
        name = f'E{len(visible)+1}'
        visible[name] = dict(zip(grounds, observations))
    for rule, op in operations.items():
        effects = {}
        rows = []
        for code, scene in visible.items():
            readings = [_ZERO if g in closed and v == _UNSEEN else v for g,v in scene.items()]
            choices = _possible(readings, op)
            effects[code] = next(iter(choices)) if len(choices) == 1 else '证据不足'
            if len(choices) > 1:
                # A latent fact changes without changing a single observed value.
                for i, facts in enumerate(product(*[(_ZERO,_ONE) if v == _UNSEEN else (v,)
                                                      for v in readings])):
                    rows.append(dict(id=f'{code}-{i}', record=code, facts=dict(zip(grounds,facts)),
                                     result=_truth(facts,op)))
        if rows:
            sketches[rule] = derive(dict(rows=rows))
        worlds[rule] = dict(answers={'依据怎样合用':_RELATIONS[rule]}, effects=effects)
    space = analyze(worlds)
    ambiguity = [code for code in visible if all(w['effects'][code] == '证据不足' for w in worlds.values())]
    lines = []
    if space['ranked']:
        complete = [k for k in space['ranked'][0]['differences'] if _UNSEEN not in visible[k].values()]
        if complete:
            scene = visible[complete[0]]
            lines.append('、'.join(g + v for g,v in scene.items()) + '。一项成立够不够，还是两项都要满足？')
    if ambiguity:
        lines.append('、'.join(g + v for g,v in visible[ambiguity[0]].items())
                     + '。同样的记录能对应相反事实，能否另作核实，还是按现有记录直接办理？')
    elif sketches:
        lines.append('有的做法还需要额外证据，先核对判断依据。')
    return dict(assumed=True, adopted=False, anchor=anchor, closed=closed, visible=visible, worlds=worlds,
                space=space, collisions=sketches, ambiguous=ambiguity,
                note=''.join(lines) or '在这些假设下不需再区分。不能据此认可证据来源或范围。')


def initial(clauses):
    hint = locate(clauses)
    if not hint:
        return None
    # One possible evidence channel, without assuming it is complete.
    spec = dict(anchor=hint['signal'], grounds=['必要依据'])
    out = infer(hint['quote'], spec)
    out['cue'] = hint
    out['note'] = (f"「{hint['signal']}」可能需要作判断。若查不到相应记录，"
                   '怎样区分确实没有和事情发生了却没记进来？先核实这两种现场是否都能发生。')
    return out
