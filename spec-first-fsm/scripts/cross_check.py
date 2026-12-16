"""Turn two or three usually coincident observations into a disputed decision.

The assistant supplies the meaning of each signal and some anchor examples.
Only finite combinations and competing explanations are derived here.
"""
from itertools import product

from finite_rules import learn
from hypothesis_space import analyze
from premises import Budget, Limit
from spec_only import keys, label, require


def _rules(rows, facts, yes, no, budget):
    entries = [set(k for k, v in zip(facts, code) if v == '1') for code in rows]
    choose = lambda samples: {i for i, code in enumerate(rows) if code in samples}
    return learn(entries, facts, choose(yes), choose(no), width=2, branches=2, budget=budget)


def _explain(rule, names):
    return [[names[token.lstrip('!')][int(token.startswith('!'))]
             for token in clause] for clause in rule]


def infer(source, detail, budget=None):
    keys(detail, 'anchor decision results factors yes no', 'excluded')
    anchor, decision = detail['anchor'], detail['decision']
    require(label(anchor) and anchor in source and label(decision), '需要原话片段和一个具体决定')
    factors, results = detail['factors'], detail['results']
    require(isinstance(factors, list) and 2 <= len(factors) <= 3, '请拆成两到三项通常会重合的事实')
    for pair in [results, *factors]:
        require(isinstance(pair, list) and len(pair) == 2 and all(map(label, pair))
                and pair[0].strip() != pair[1].strip(), '结果与每项事实均需要两个明确的不同说法')
    require(len({s.strip() for f in factors for s in f}) == 2 * len(factors), '事实描述请勿重复')
    names = {f'f{i}': row for i, row in enumerate(factors)}
    codes = [''.join(t) for t in product('01', repeat=len(factors))]
    yes, no, excluded = detail['yes'], detail['no'], detail.get('excluded', {})
    for group in [yes, no]:
        require(isinstance(group, list) and group and all(c in codes for c in group)
                and len(group) == len(set(group)), '两种结果都需要至少一个有效例子，编号不可重复')
    require(isinstance(excluded, dict) and set(excluded) <= set(codes)
            and all(map(label, excluded.values())), '每个排除的现场都要说明理由')
    note = ('现场、处置和排除理由都只是假设。每个候选规则最多两种做法，'
            '每种最多两个条件。未列出不等于禁止，推导不代表现实可行。')
    report = dict(assumed=True, anchor=anchor, excluded=excluded, note=note)
    conflict = sorted(set(yes) & set(no) | (set(yes) | set(no)) & set(excluded))
    if conflict:
        return dict(report, status='conflict', rows=conflict, reason='同一现场要求冲突或被排除')
    rows = [c for c in codes if c not in excluded]
    scenes = {c: [p[bit == '0'] for p, bit in zip(factors, c)] for c in codes}
    budget = budget or Budget()
    try:
        rules = _rules(rows, list(names), yes, no, budget)
        if not rules:
            return dict(report, status='review', reason='当前条件和规则范围无法同时解释这些例子')
        # Record a separate counterfactual for each exclusion. The question of
        # feasibility is logically prior. Never rank an excluded case directly.
        hidden = []
        for c, reason in sorted(excluded.items()):
            relaxed = _rules(rows + [c], list(names), yes, no, budget)
            if len(relaxed) > len(rules):
                hidden.append(dict(code=c, facts=scenes[c], reason=reason,
                                   additional=len(relaxed) - len(rules)))
    except Limit as err:
        return dict(report, status='unknown', reason=str(err))
    worlds, witnesses = {}, {}
    for i, mask in enumerate(sorted(rules), 1):
        name = f'h{i}'
        effects = {c: results[0 if mask & (1 << j) else 1] for j, c in enumerate(rows)}
        worlds[name] = dict(effects=effects, answers=effects)
        witnesses[name] = _explain(rules[mask], names)
    ranking = analyze(worlds)
    report.update(hypotheses=len(rules), hidden=hidden, status=ranking['status'],
                  reason=ranking['reason'], proposals=[])
    for entry in ranking['ranked']:
        code = entry['question']
        pair = entry['pair']
        # Preserve two concrete rules, their difference and the actual context.
        examples = [dict(if_any=witnesses[k], result=worlds[k]['effects'][code]) for k in pair]
        item = dict(scene='，'.join(scenes[code]), decision=decision, left=results[0], right=results[1])
        report['proposals'].append(dict(code=code, bits=entry['bits'], item=item,
                                        witnesses=examples, differences=entry['differences']))
    if not report['proposals'] and hidden:
        report['reason'] = '现有范围内没有要问的分歧。先核实排除的理由，放回某一个现场能区分更多解释。'
    return report
