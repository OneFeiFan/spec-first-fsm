"""Induce small alternative preconditions for one action in a premises model.

The other actions and the writes are fixed modeling assumptions. The search
keeps hypotheses separate from business decisions and never authorizes a freeze.
"""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read, sha
from finite_rules import basis, complexity, learn, matches, predicate
from premises import Budget, Limit, after, validate
from reply_review import tentative_text
from spec_only import digest, require


def permitted(action, state):
    return all((k[0] != '!') == (k.removeprefix('!') in state)
               for k in action.get('requires', ()))


def check_quote(source, quote, budget):
    """Inspect surrounding words as well as the citation. This is a cue, not an NLP proof."""
    budget.check()
    pos = source.find(quote)
    require(pos >= 0, '缺少连续引文')
    while pos >= 0:
        budget.check(1 + len(source) // 512)
        sep = r'[，。；？！,;?!.\n]'
        left = re.split(sep, source[:pos])[-1]
        after_quote = source[pos + len(quote):]
        right = '' if re.match(sep, quote[-1]) else re.split(sep, after_quote)[0]
        context = left + quote + right
        question = not re.match(sep, quote[-1]) and re.match(r'[^，。；？！,;?!.\n]*[?？]', after_quote)
        require(not (tentative_text(context) or question or re.search('[?？]', quote)),
                '引文所在分句含问题或未定措辞，不能当作已知结果')
        pos = source.find(quote, pos + 1)


def target_of(model, budget):
    budget.check()
    validate(model)
    targets = [a for a, row in model['actions'].items() if not row.get('fixed')]
    require(len(targets) == 1, '只学习一个动作。其余动作须明确标记 fixed，不能猜测同时变化的写入或权限')
    for quote in sorted({e['quote'] for e in model['examples'] if e['status'] == 'given'}):
        check_quote(model['source'], quote, budget)
    return targets[0]


def potential(model, target, budget):
    """Explore the upper graph with the unknown guard open, hard guards intact."""
    start = frozenset(model['initial'])
    graph, index, contexts = {}, {}, []
    queue, found = deque([start]), {start}
    while queue:
        state = queue.popleft()
        budget.check(1 + len(model['actions']))
        if len(found) > 4096:
            raise Limit('潜在可达状态超过 4096，保留假设后分片')
        edges = graph[state] = {}
        for a, row in sorted(model['actions'].items()):
            if not permitted(row, state):
                continue
            if a == target:
                index[state] = len(contexts)
                contexts.append(state)
            nxt = after(row, state)
            edges[a] = nxt
            if nxt not in found:
                queue.append(nxt)
                found.add(nxt)
    return start, graph, index, contexts


def observe(model, target, index, budget):
    """Validate every prefix, including fixed actions and required literals."""
    evidence, issues = [], []
    for example in model['examples']:
        st = frozenset(model['initial'])
        for step, a in enumerate(example['trace']):
            budget.check()
            ok = step + 1 < len(example['trace']) or example['allow']
            row = model['actions'][a]
            holds = permitted(row, st)
            record = dict(id=example['id'], step=step, action=a, before=sorted(st),
                          status=example['status'], allow=ok)
            if (ok and not holds) or (not ok and holds and a != target):
                issues.append(dict(record, reason='固定动作或硬前提与样例不符'))
                break
            if a == target and holds:
                evidence.append(dict(record, index=index[st]))
            if ok:
                st = after(row, st)
    return evidence, issues


def walk(start, graph, index, target, allow_mask, budget):
    """Reachability for one hypothesis or the common permitted prefix graph."""
    parents, work = {start: None}, deque([start])
    applicable = 0
    while work:
        st = work.popleft()
        budget.check(len(graph[st]) + 1)
        if st in index:
            applicable |= 1 << index[st]
        for a, nxt in graph[st].items():
            if a == target and not (allow_mask >> index[st]) & 1:
                continue
            if nxt not in parents:
                parents[nxt] = st, a
                work.append(nxt)
    return applicable, parents


def path_to(st, parents):
    path = []
    while parents[st] is not None:
        st, a = parents[st]
        path.append(a)
    return path[::-1]


def replay(model, target, rule, steps):
    st, trace = frozenset(model['initial']), []
    for a in steps:
        row = model['actions'][a]
        ok = permitted(row, st) and (a != target or matches(rule, st))
        if ok:
            st = after(row, st)
        trace.append(dict(action=a, allow=ok, after=sorted(st)))
    return trace


def implication_review(attrs, rows, evidence, worlds, budget):
    """Compare the finite sample with the union of possible reachable decisions."""
    def record(i, ok):
        return (rows[i] & set(attrs)) | ({'@allow'} if ok else set())

    fields = [*attrs, '@allow']
    observations = [record(e['index'], e['allow']) for e in evidence if e['status'] == 'given']
    budget.check(len(rows) * len(worlds))
    seen = {}
    for w in worlds:
        for i, ok in enumerate(w['decisions']):
            if ok is not None:
                seen.setdefault(record(i, ok), dict(index=i, world=w['id'], allow=ok))
    sample = basis(observations, fields, budget)
    for imp in sample:
        if imp['vacuous']:
            continue
        # A single witness can reverse one consequence but leave another intact.
        imp['exceptions'] = {}
        for consequence in imp['add']:
            for ob, witness in seen.items():
                budget.check()
                if set(imp['when']) <= ob and consequence not in ob:
                    imp['exceptions'][consequence] = witness
                    break
    return dict(sample=sample, possible=basis(list(seen), fields, budget),
                sample_rows=len(observations), projected_possible_rows=len(seen),
                note='仅在各自的表内成立。样例不含的一组前提可能让蕴含空真。映射省略硬前提失败处。')


def lost_permissions(common, graph, index, worlds, budget):
    """Adding a fact may remove permission. This is a question, never a violation."""
    changes = []
    for state in common:
        if state not in index:
            continue
        for a, nxt in graph[state].items():
            if not state < nxt:
                continue
            budget.check(len(worlds) + 1)
            first, second = index[state], index.get(nxt)
            loss, stays = [], []
            for w in worlds:
                if w['decisions'][first]:
                    allowed = second is not None and w['decisions'][second]
                    (stays if allowed else loss).append(w['id'])
            if loss:
                changes.append(dict(before=first, after=second, added=sorted(nxt - state),
                                    post=sorted(nxt), fails_required=second is None,
                                    prefix=path_to(state, common), action=a, lose=loss, retain=stays))
    return changes


def solve(model, budget, *, width=2, branches=2, implications=True):
    target = target_of(model, budget)
    action = model['actions'][target]
    attrs = sorted(action.get('test', model['facts']))
    result = dict(input=digest(model), target=target, fields=attrs,
                  adopted=False, frozen=False,
                  syntax=dict(width=width, branches=branches),
                  assumptions='固定动作、初始值、可用字段、写入、拒绝无副作用及同一状态下结果确定',
                  assumed_samples=[e['id'] for e in model['examples'] if e['status'] == 'assumed'])
    start, graph, index, rows = potential(model, target, budget)
    evidence, issues = observe(model, target, index, budget)
    result.update(contexts=[sorted(row) for row in rows], observations=evidence, issues=issues)
    hard = [e for e in evidence if e['status'] == 'given']
    soft = [e for e in evidence if e['status'] == 'assumed']
    labels = [{e['index'] for e in hard if e['allow'] == ok} for ok in (False, True)]
    for i in sorted(labels[0] & labels[1]):
        issues.append(dict(status='given', before=sorted(rows[i]),
                           samples=[e['id'] for e in hard if e['index'] == i],
                           reason='同一已编码状态的办理结果相反。请核对来源、时间、身份和不同历史'))
    if any(row['status'] == 'given' for row in issues):
        return dict(result, status='revise', reason='已知样例在当前状态或写入定义下不相容')
    if not hard:
        return dict(result, status='revise', reason='目标动作没有可供学习的已知判例，请给出具体结果或改用政策比较')
    negative, positive = labels
    rules = learn(rows, attrs, positive, negative, width=width, branches=branches, budget=budget)
    if not rules:
        return dict(result, status='revise',
                    reason='限定的字段或规则分支不足以解释样例。请核实抽象后再扩展，不据此宣布需求矛盾')
    # Two masks agreeing on reachable states have the same transition system.
    # Count behaviors, not spellings. Different masks may differ only behind a denial.
    reps = {}
    for mask, rule in rules.items():
        applicable, _ = walk(start, graph, index, target, mask, budget)
        k = applicable, mask & applicable
        if k not in reps or complexity(rule) < complexity(reps[k]):
            reps[k] = rule
    worlds = []
    common_mask = (1 << len(rows)) - 1
    hard_tests = tuple(action.get('requires', []))
    for (applicable, allowed), rule in sorted(reps.items(), key=lambda pair: complexity(pair[1])):
        budget.check(len(rows))
        common_mask &= allowed
        decisions = [bool(allowed >> i & 1) if applicable >> i & 1 else None
                     for i in range(len(rows))]
        for e in hard:
            budget.check()
            require(decisions[e['index']] == e['allow'], '候选规则未覆盖已知样例')
        budget.check(len(soft))
        conditional = not issues and all(decisions[e['index']] == e['allow'] for e in soft)
        ident = digest([target, decisions, result['contexts']])[:16]
        worlds.append(dict(id=ident, rule=rule, decisions=decisions,
                           predicate=predicate([hard_tests + clause for clause in rule]),
                           fits_also_assumed=conditional))
    require(len({w['id'] for w in worlds}) == len(worlds), '行为摘要冲突')
    _, common = walk(start, graph, index, target, common_mask, budget)
    questions = []
    for st in common:
        if st not in index:
            continue
        i = index[st]
        budget.check(len(worlds))
        allow, deny = [], []
        for w in worlds:
            require(w['decisions'][i] is not None, '共同前缀后缺少决定')
            (allow if w['decisions'][i] else deny).append(w)
        if not allow or not deny:
            continue
        steps = path_to(st, common) + [target]
        budget.check(len(steps) * 2)
        left = replay(model, target, allow[0]['rule'], steps)
        right = replay(model, target, deny[0]['rule'], steps)
        require(left[:-1] == right[:-1] and all(x['allow'] for x in left) and not right[-1]['allow'],
                '区别场景不能同时重放')
        questions.append(dict(index=i, before=sorted(st), steps=steps,
                              split=[len(allow), len(deny)], yes=allow[0]['id'], no=deny[0]['id'],
                              allow_trace=left, deny_trace=right))
    require(len(worlds) == 1 or questions, '不同的行为没有可重放的区别')
    result.update(status='conditional', worlds=worlds, questions=questions, mask_count=len(rules),
                  potential_losses=lost_permissions(common, graph, index, worlds, budget),
                  also_fit_assumed=sum(w['fits_also_assumed'] for w in worlds))
    if implications:
        result['implications'] = implication_review(attrs, rows, evidence, worlds, budget)
    return result


def page(model, result):
    if result['status'] != 'conditional':
        return '# 先核对推演条件\n\n' + result['reason'] + '\n'
    if not result['questions']:
        return ('# 当前规则给出相同结果\n\n'
                '只在这些样例、动作和字段范围内一致。请另查遗漏的角色、动作和例外，尚未批准。\n')
    q = result['questions'][0]
    row = model['actions'][result['target']]
    trail = '，再'.join(model['actions'][a]['text'] for a in q['steps'][:-1])
    facts = '、'.join('“' + model['facts'][k] + '”' for k in q['before'])
    absent = '、'.join('“' + model['facts'][k] + '”' for k in sorted(set(model['facts']) - set(q['before'])))
    advance = ('假如先' + trail + '。' if trail else '假如从约定的起点直接办理。')
    if absent:
        advance += absent + ('都' if len(model['facts']) - len(q['before']) > 1 else '') + '不成立。'
    return '\n'.join(['# 试一件还没定的事', '', advance,
                     '', '**现在能不能' + row['text'] + '？**', '',
                     '可以照常办，也可以拒绝并保持原样。如果前面的步骤就办不到，先指出那一步。', '',
                     '复核场景时用到的已满足条件为' + (facts or '空集') + '。', ''])


def modules(*extra):
    names = ('learn_rules', 'finite_rules', 'premises', 'spec_only', 'contrast', 'reply_review', *extra)
    return {n: sha(Path(__file__).with_name(n + '.py')) for n in names}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--width', type=int, default=2)
    ap.add_argument('--branches', type=int, default=2)
    ap.add_argument('--no-basis', action='store_true')
    ap.add_argument('--work', type=int, default=600000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        model = read(args.input)
        budget = Budget(args.work, args.ms)
        try:
            r = solve(model, budget, width=args.width, branches=args.branches,
                      implications=not args.no_basis)
        except (Limit, RecursionError) as ex:
            r = dict(status='unknown', reason=str(ex), input=digest(model), frozen=False, adopted=False)
        r['stats'] = budget.stats()
        r['format'] = 'learn-rules-1'
        r['modules'] = modules()
        r['seal'] = digest(r)
        human = page(model, r)
        args.out.mkdir(exist_ok=False, parents=True)
        for name, obj in (('input', model), ('rules', r)):
            (args.out / (name + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                     encoding='utf8')
        (args.out / 'scene.md').write_text(human, encoding='utf8')
        print(r['status'], len(r.get('worlds', ())), 'behaviors,', len(r.get('questions', ())), 'scenes')
        return {'conditional': 0, 'revise': 1, 'unknown': 3}[r['status']]
    except (KeyError, TypeError, ValueError, OSError, AttributeError, IndexError) as ex:
        print('依据或模型不完整', ex, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
