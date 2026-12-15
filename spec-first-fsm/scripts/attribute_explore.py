"""Explore a finite decision with incomplete observations.

A record denotes one independently completable example. A rule is universal.
Absence of a field in a record is unknown, not a negative observation.
"""
import argparse
from itertools import combinations, product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from finite_rules import basis, complexity, learn, predicate
from learn_rules import check_quote, modules
from premises import Budget, Limit
from spec_only import digest, keys, label, require


def validate(m, b):
    keys(m, 'source attributes ask rules records case')
    attrs = m['attributes']
    require(label(m['source']) and isinstance(attrs, dict) and attrs, '请给出原话和属性')
    if len(attrs) > 10:
        raise Limit('超过 10 个二值属性，先拆成一项决定')
    for k, pair in attrs.items():
        require(k.isidentifier() and isinstance(pair, list) and len(pair) == 2
                and all(map(label, pair)) and pair[0] != pair[1], '每个属性要有两种互斥的具体说法')
    ask = m['ask']
    keys(ask, 'anchor question yes no')
    require(all(map(label, ask.values())) and ask['yes'] != ask['no'] and ask['anchor'] in m['source'],
            '要说明哪件事、两种后果和哪句原话引出了问题')
    require(isinstance(m['rules'], list) and isinstance(m['records'], list), '规则和记录必须分开列出')
    ids = set()

    def fields(d):
        require(isinstance(d, dict) and d.keys() <= attrs.keys() and all(type(x) is bool for x in d.values()),
                '只能记录已经声明的布尔值，没查到的属性不要填写')

    for kind in ('rules', 'records'):
        for r in m[kind]:
            b.check()
            keys(r, 'id quote when then' if kind == 'rules' else 'id quote known outcome')
            require(label(r['id']) and r['id'] not in ids and label(r['quote']), '编号重复或缺少原话')
            ids.add(r['id'])
            check_quote(m['source'], r['quote'], b)
            if kind == 'rules':
                fields(r['when'])
                require(r['then'] is None or type(r['then']) is bool, '规则结论须为允许、拒绝或情景不可能')
            else:
                fields(r['known'])
                require(type(r['outcome']) is bool, '观察样例须明确实际结果')
    keys(m['case'], 'known quote')
    fields(m['case']['known'])
    require(label(m['case']['quote']) and m['case']['quote'] in m['source'], '待问情境需要原话出处')


def holds(row, known):
    return all((k in row) == v for k, v in known.items())


def table(m, b):
    """Separate explicit impossible combinations from contradictory decisions."""
    rows, exclude, collisions, fixed = [], [], [], {}
    matched = {r['id']: 0 for r in m['rules']}
    active = dict.fromkeys(matched, 0)
    names = sorted(m['attributes'])
    for values in product((False, True), repeat=len(names)):
        b.check(1 + len(m['rules']))
        row = frozenset(k for k, x in zip(names, values) if x)
        hits = [r for r in m['rules'] if holds(row, r['when'])]
        for r in hits:
            matched[r['id']] += 1
        bans = [r['id'] for r in hits if r['then'] is None]
        results = {r['then'] for r in hits if r['then'] is not None}
        just = [r['id'] for r in hits if r['then'] is not None]
        if len(results) == 2:
            collisions.append(dict(before=sorted(row), conflicting=just, excluded_by=bans))
        if bans:
            exclude.append(dict(before=sorted(row), by=bans, other_rules=just))
            continue
        for rid in just:
            active[rid] += 1
        if len(results) == 1:
            fixed[len(rows)] = results.pop()
        rows.append(row)
    vacuous = [r['id'] for r in m['rules'] if r['then'] is not None and active[r['id']] == 0]
    return rows, fixed, dict(matched=matched, admissible=active, excluded=exclude,
                             collisions=collisions, vacuous=vacuous)


def mask_of(indices):
    return sum(1 << i for i in indices)


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def patterns(m, rows, fixed, b):
    constraints, conflict = {}, []
    forced = dict(fixed)
    for r in m['records']:
        b.check(1 + len(rows))
        candidates = [i for i, row in enumerate(rows)
                      if holds(row, r['known']) and fixed.get(i, r['outcome']) == r['outcome']]
        constraints[r['id']] = mask_of(candidates)
        if not candidates:
            conflict.append(dict(record=r['id'], reason='没有与该记录和规则同时相容的情境'))
        elif len(candidates) == 1:
            i = candidates[0]
            if i in forced and forced[i] != r['outcome']:
                conflict.append(dict(record=r['id'], reason='同一组完整属性被要求给出相反决定',
                                     others=[k for k, bits in constraints.items()
                                             if k != r['id'] and bits == 1 << i]))
            forced[i] = r['outcome']
    return forced, constraints, conflict


def infer(m, rows, forced, constraints, width, branches, b):
    labels = [{i for i, ok in forced.items() if ok == result} for result in (False, True)]
    candidates = learn(rows, sorted(m['attributes']), labels[1], labels[0],
                       width=width, branches=branches, budget=b)
    worlds, completions = [], dict.fromkeys(constraints, 0)
    for mask, rule in sorted(candidates.items(), key=lambda item: complexity(item[1])):
        b.check(len(constraints) + 1)
        options = {r['id']: constraints[r['id']] & (mask if r['outcome'] else ~mask)
                   for r in m['records']}
        if not all(options.values()):
            continue
        for key, bits in options.items():
            completions[key] |= bits
        b.check(len(rows))
        outcomes = [bool(mask >> i & 1) for i in range(len(rows))]
        worlds.append(dict(id=digest([m['attributes'], [sorted(row) for row in rows], outcomes])[:16],
                           rule=rule, predicate=predicate(rule), decisions=outcomes,
                           witness={k: next(indices(v)) for k, v in options.items()}))
    require(len({w['id'] for w in worlds}) == len(worlds), '行为摘要冲突')
    return worlds, completions


def summarize_records(m, rows, completions, b):
    result = {}
    for r in m['records']:
        options = list(indices(completions[r['id']]))
        b.check(len(options) * len(m['attributes']))
        certain, open_fields = {}, []
        for k in sorted(set(m['attributes']) - set(r['known'])):
            values = {k in rows[i] for i in options}
            if len(values) == 1:
                certain[k] = values.pop()
            else:
                open_fields.append(k)
        result[r['id']] = dict(completions=options, unknown=open_fields, model_only=certain)
    return result


def classify(m, rows, worlds, b):
    """At fixed facts, policies disagree. Under a fixed policy, facts may matter."""
    case = m['case']['known']
    options = [i for i, row in enumerate(rows) if holds(row, case)]
    if not options:
        return dict(kind='impossible', rows=[]), []
    b.check(len(worlds) * len(options))
    questions, choices = [], set()
    for i in options:
        ok = [w['id'] for w in worlds if w['decisions'][i]]
        no = [w['id'] for w in worlds if not w['decisions'][i]]
        if ok:
            choices.add(True)
        if no:
            choices.add(False)
        if ok and no:
            questions.append(dict(index=i, yes=ok[0], no=no[0], split=[len(ok), len(no)]))
    needs_facts = any(len({w['decisions'][i] for i in options}) > 1 for w in worlds)
    kind = ('mixed' if needs_facts else 'policy') if questions else ('facts' if needs_facts else 'same')
    # Minimum subsets sufficient to resolve all within-policy variation here.
    remaining = sorted(set(m['attributes']) - set(case))
    distinguishers = []
    if needs_facts:
        profiles = {i: tuple(w['decisions'][i] for w in worlds) for i in options}
        for n in range(1, len(remaining) + 1):
            for subset in combinations(remaining, n):
                groups = {}
                b.check(len(options) * (n + len(worlds)))
                for i in options:
                    projection = tuple(k in rows[i] for k in subset)
                    if groups.setdefault(projection, profiles[i]) != profiles[i]:
                        break
                else:
                    distinguishers.append(list(subset))
            if distinguishers:
                break
    return dict(kind=kind, rows=options, possible=sorted(choices),
                minimum_fact_sets=distinguishers), questions


def evidence_routes(m, rows, worlds, recs, options, b):
    """A missing historical fact is not a policy choice.

    The same policy can occur on both sides of a check. A single recorded
    completion is just a witness, so use every compatible completion here.
    """
    routes = []
    if not options:
        return routes
    b.check(len(worlds) * len(options))
    current = {w['id']: tuple(w['decisions'][i] for i in options) for w in worlds}
    groups = set(current.values())
    if len(groups) < 2:
        return routes
    for sample in m['records']:
        item = recs[sample['id']]
        for field in item['unknown']:
            branches = []
            for value in (False, True):
                b.check(len(item['completions']) + 1)
                choices = [i for i in item['completions'] if (field in rows[i]) == value]
                b.check(len(worlds) * (len(choices) + len(options) + 1))
                keep, witnesses = [], {}
                for w in worlds:
                    prior = next((i for i in choices if w['decisions'][i] == sample['outcome']), None)
                    if prior is None:
                        continue
                    keep.append(w['id'])
                    for i in options:
                        outcome = w['decisions'][i]
                        if outcome not in witnesses:
                            witnesses[outcome] = dict(world=w['id'], record_index=prior, case_index=i)
                require(witnesses, '历史补证分支缺少见证')
                branches.append(dict(value=value, remaining=len(keep), outcomes=sorted(witnesses),
                                     case_profiles=len({current[k] for k in keep}),
                                     witnesses={str(v): x for v, x in witnesses.items()}))
            useful = sum(len(x['outcomes']) == 1 for x in branches)
            worst = max(x['remaining'] for x in branches)
            worst_cases = max(x['case_profiles'] for x in branches)
            if useful or worst_cases < len(groups):
                routes.append(dict(record=sample['id'], field=field, branches=branches,
                                   settles=useful, worst=worst, worst_cases=worst_cases))
    return sorted(routes, key=lambda x: (-x['settles'], x['worst_cases'], x['record'], x['field']))


def explore(m, rows, worlds, width, b):
    """Supported but unconfirmed universal implications, with a refuting example.

    Only attributes explicitly present in a record count as direct support.
    Facts implied by the grammar must not be used as independent evidence.
    """
    attrs = sorted(m['attributes'])
    candidate_masks = [mask_of(i for i, val in enumerate(w['decisions']) if val) for w in worlds]
    total = (1 << len(rows)) - 1
    result = []
    # Keep the weakest supported antecedents, separately for each consequence.
    for size in range(min(width, len(attrs)) + 1):
        for fields in combinations(attrs, size):
            for values in product((False, True), repeat=size):
                when = dict(zip(fields, values))
                b.check(1 + len(rows) * (size + 1))
                extent = mask_of(i for i, row in enumerate(rows) if holds(row, when))
                if not extent:
                    continue
                for outcome in (True, False):
                    b.check(len(m['records']) + len(result) + 1)
                    support = [r['id'] for r in m['records']
                               if r['outcome'] == outcome and when.items() <= r['known'].items()]
                    if not support:
                        continue
                    if any(x['then'] == outcome and x['when'].items() <= when.items() for x in result):
                        continue
                    pro, con = None, None
                    for w, accepted in zip(worlds, candidate_masks):
                        b.check()
                        wrong = extent & (~accepted if outcome else accepted)
                        if wrong and con is None:
                            con = dict(world=w['id'], index=next(indices(wrong)))
                        if not wrong and pro is None:
                            pro = w['id']
                        if pro and con:
                            break
                    if pro and con:
                        result.append(dict(when=when, then=outcome, support=support,
                                           consistent=pro, exception=con))
    # The full decision row includes the outcome. Reachability is not implied.
    attributes = [*attrs, '@allow']
    both = set()
    for w, mask in zip(worlds, candidate_masks):
        b.check(len(rows))
        for i in indices(mask):
            both.add(rows[i] | {'@allow'})
        for i in indices(total ^ mask):
            both.add(rows[i])
    return dict(candidates=result, possible_basis=basis(list(both), attributes, b))


def solve(m, b, *, width=2, branches=2):
    validate(m, b)
    rows, fixed, audit = table(m, b)
    out = dict(input=digest(m), adopted=False, frozen=False, audit=audit,
               contexts=[sorted(row) for row in rows], syntax=dict(width=width, branches=branches))
    if not rows or any(not x['excluded_by'] for x in audit['collisions']):
        return dict(out, status='revise', reason='场景域为空，或同一可用场景有相反的明确要求')
    forced, constraints, conflict = patterns(m, rows, fixed, b)
    if conflict:
        return dict(out, status='revise', reason='观察记录与规则不相容', issues=conflict)
    if not m['records'] and not fixed:
        return dict(out, status='revise', reason='只有场景限制，连一条关于办理结果的依据也没有')
    worlds, completions = infer(m, rows, forced, constraints, width, branches, b)
    if not worlds:
        return dict(out, status='revise', reason='当前语法没有相容的解释。核对样例、字段和范围，不能断言业务无解')
    records = summarize_records(m, rows, completions, b)
    decision, questions = classify(m, rows, worlds, b)
    evidence = (evidence_routes(m, rows, worlds, records, decision['rows'], b)
                if decision['kind'] == 'policy' else [])
    detail = explore(m, rows, worlds, width, b)
    for q in questions:
        b.check(len(detail['candidates']) + 1)
        q['tests'] = [i for i, rule in enumerate(detail['candidates'])
                      if holds(rows[q['index']], rule['when'])]
    questions.sort(key=lambda q: (-len(q['tests']), -min(q['split']), q['index']))
    return dict(out, status='conditional', worlds=worlds, records=records, case=decision,
                questions=questions, evidence=evidence, implications=detail,
                assumptions='只比较声明的二值属性和允许情境。每条记录可独立补全。未证明实际可达。')


def page(m, r):
    if r['status'] != 'conditional':
        return '# 先核实依据\n\n' + r['reason'] + '\n'
    case, ask = r['case'], m['ask']
    caveat = ('\n\n另有规则被排除条件挡住，先核对 audit 中的空前提或被挡住的冲突。'
              if r['audit']['vacuous'] or r['audit']['collisions'] else '')
    if case['kind'] == 'impossible':
        return '# 情景被现有条件排除\n\n先核实排除条件，不能把情景不可能解释成拒绝。' + caveat + '\n'
    if case['kind'] == 'same':
        value = 'yes' if case['possible'][0] else 'no'
        return ('# 这些解释在这一例上没有分歧\n\n在当前字段和学习范围内，' + ask[value] +
                '。没有替业务方作决定。' + caveat + '\n')
    if case['kind'] in ('mixed', 'facts'):
        field = case['minimum_fact_sets'][0][0]
        pos, neg = m['attributes'][field]
        more = ('核实事实后，部分情况仍然需要定规则。' if case['kind'] == 'mixed'
                else '当前解释在同一组事实上没有分歧。先把缺的情况核对清楚。')
        return ('# 先查一件事实\n\n“' + m['case']['quote'] + '”这一次，是“' + pos +
                '”还是“' + neg + '”？也可以保留未知。\n\n' + more + caveat + '\n')
    return ('# 需要决定一条规则\n\n' + m['case']['quote'].rstrip('。？?') +
            '。**' + ask['question'] + '**\n\n一种做法是“' + ask['yes'] +
            '”，另一种是“' + ask['no'] + '”。如果这种情形本来就不会发生，先补上原因。' + caveat + '\n')


def evidence_page(m, r):
    """Keep records to consult separate from the one question shown to the owner."""
    lines = ['# 先查什么记录', '']
    if r['status'] != 'conditional':
        return '\n'.join([*lines, r['reason'], ''])
    kind = r['case']['kind']
    if kind != 'policy':
        reason = {'same': '本例各套解释给出相同结果。',
                  'impossible': '先复核排除本例的依据。',
                  'mixed': '先核实本次缺少的事实，缩小这次的情境后再判断。',
                  'facts': '先核实本次缺少的事实，当前分歧不需要另定规则。'}[kind]
        return '\n'.join([*lines, reason + '本轮未筛选旧记录。', ''])
    if not r['evidence']:
        return '\n'.join([*lines, '未找到单独核实旧记录中的一个字段就有机会决定本例的办法。', ''])
    route = r['evidence'][0]
    rec = next(x for x in m['records'] if x['id'] == route['record'])
    lines.extend(['如果有独立记录可查，先看“' + rec['quote'] + '”这次。', ''])
    for part in route['branches']:
        label_text = m['attributes'][route['field']][0 if part['value'] else 1]
        if len(part['outcomes']) == 1:
            answer = m['ask']['yes' if part['outcomes'][0] else 'no']
            outcome = '在当前规则范围内，待问这一例就有了一致结果，' + answer + '。'
        else:
            outcome = '待问这一例仍有两种结果。'
        lines.append('- 查到“' + label_text + '”时，' + outcome)
    return '\n'.join([*lines, '', '未必留有可靠记录。查不到就保留未知，不能默认当时满足了某项条件。', ''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--width', type=int, default=2)
    ap.add_argument('--branches', type=int, default=2)
    ap.add_argument('--work', type=int, default=600000)
    ap.add_argument('--ms', type=int, default=6000)
    a = ap.parse_args()
    try:
        m = read(a.input)
        b = Budget(a.work, a.ms)
        try:
            r = solve(m, b, width=a.width, branches=a.branches)
        except (Limit, RecursionError) as e:
            r = dict(status='unknown', reason=str(e), input=digest(m), adopted=False, frozen=False)
        r.update(stats=b.stats(), format='attribute-explore-1', modules=modules('attribute_explore'))
        r['seal'] = digest(r)
        content = page(m, r)
        a.out.mkdir(exist_ok=False, parents=True)
        for k, obj in (('input', m), ('attributes', r)):
            (a.out / (k + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                              encoding='utf8')
        (a.out / 'scene.md').write_text(content, encoding='utf8')
        (a.out / 'evidence.md').write_text(evidence_page(m, r), encoding='utf8')
        print(r['status'], r.get('case', {}).get('kind'), len(r.get('worlds', [])), 'behaviors')
        return {'conditional': 0, 'revise': 1, 'unknown': 3}[r['status']]
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError) as ex:
        print('来源、属性或范围有误', ex, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
