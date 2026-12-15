"""Choose a question for a fixed finite set of visible outcomes. No priors or decisions."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product
import json
from math import prod
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from premises import Budget, Limit
from spec_only import keys, label, require


def _prepare(m, b):
    keys(m, 'worlds questions', 'cost_basis')
    outcomes, questions = m['worlds'], m['questions']
    require(isinstance(outcomes, dict) and outcomes and isinstance(questions, dict),
            '须列出非空世界及各题的回复表')
    b.check(len(outcomes) + len(questions))
    require(all(label(w) and label(v) for w, v in outcomes.items()), '世界与结果类须为非空文本')
    replies, active, held, domains = {}, [], [], {}
    for q, item in questions.items():
        keys(item, 'replies', 'cost risk deferred domains one_per')
        table = item['replies']
        b.check(len(outcomes))
        require(label(q) and isinstance(table, dict) and table.keys() == outcomes.keys(),
                '每道题都须列全各世界下的可行回复')
        require(type(item.get('deferred', False)) is bool, 'deferred 须为布尔值')
        if 'risk' in item:
            require(type(item['risk']) is int and 1 <= item['risk'] <= 3, '风险须为 1 到 3 的整数')
        if 'cost' in item:
            require(type(item['cost']) is int and item['cost'] > 0, '题目成本须为正整数')
        (held if item.get('deferred') else active).append(q)
        if 'domains' in item:
            require(isinstance(item['domains'], list), '提问题设需要逐一列出相容的世界组')
            domains[q] = []
            for group in item['domains']:
                require(isinstance(group, list) and group, '每个可用的题设须有非空范围')
                b.check(len(group))
                require(all(label(w) and w in outcomes for w in group) and len(set(group)) == len(group),
                        '题设组中有未知或重复的世界')
                domains[q].append(frozenset(group))
        replies[q] = {}
        for w, values in table.items():
            require(isinstance(values, list) and values, '可行回复须为非空列表')
            b.check(len(values))
            require(all(map(label, values)), '回复标签须为非空文本')
            replies[q][w] = frozenset(values)
        if 'one_per' in item:
            units = item['one_per']
            b.check(len(outcomes))
            require(isinstance(units, dict) and units.keys() == outcomes.keys() and
                    all(label(v) for v in units.values()) and all(len(v) == 1 for v in replies[q].values()),
                    '逐类唯一的回复表需要每个世界的类别和确定答复')

    priced = any('cost' in item for item in questions.values())
    require(('cost_basis' not in m and not priced) or (priced and label(m.get('cost_basis'))),
            '显式成本与统一的计量依据须一起给出')
    require(not priced or all('cost' in questions[q] for q in active), '可问题不能混用不同成本口径')
    require(len({'risk' in questions[q] for q in active}) <= 1, '可问题的风险请全部给出或全部省略')
    active.sort()
    held.sort()
    return replies, active, held, domains


def _protected(replies, held, worlds, b):
    """Support of each jointly possible answer to all parked questions."""
    support = defaultdict(set)
    if held:
        for w in worlds:
            parts = [replies[q][w] for q in held]
            b.check(len(held) * prod(map(len, parts)))
            for values in product(*parts):
                support[values].add(w)
    return held, support.values()


def _rank(m, state, replies, active, parked, domains, b):
    """Build overlapping branches by filtering, never summing their sizes."""
    questions, outcomes = m['questions'], m['worlds']
    held, supports = parked

    def build_branches(q):
        groups = defaultdict(set)
        for w in state:
            b.check(len(replies[q][w]))
            for a in replies[q][w]:
                groups[a].add(w)
        return {a: frozenset(groups[a]) for a in sorted(groups)}

    # Reply renaming can hide a direct repeat even when every pair of
    # parked replies overlaps and the support test alone would let it pass.
    aliases = {frozenset(build_branches(q).values()) for q in held}
    moves, excluded, unavailable = {}, [], []
    for q in active:
        if 'one_per' in questions[q]:
            units = questions[q]['one_per']
            seen = {}
            b.check(len(state))
            if any(seen.setdefault(units[w], replies[q][w]) != replies[q][w] for w in state):
                unavailable.append(q)
                continue
        if q in domains:
            b.check(1 + len(state) * len(domains[q]))
            if not any(state <= region for region in domains[q]):
                unavailable.append(q)
                continue
        groups = build_branches(q)
        if aliases and frozenset(groups.values()) in aliases:
            excluded.append(q)
            continue
        # Every surviving branch must retain every jointly parked reply.
        blocked = False
        for child in groups.values():
            for support in supports:
                b.check(min(len(child), len(support)))
                if child.isdisjoint(support):
                    blocked = True
                    break
            if blocked:
                break
        if blocked:
            excluded.append(q)
        else:
            moves[q] = groups

    # A test with a universal reply never helps in the worst case.
    useful = [q for q, branches in moves.items() if state not in branches.values()]
    b.check(len(state) * (1 + len(useful)))
    profiles = {w: (outcomes[w], tuple(replies[q][w] for q in useful)) for w in state}

    def counts(group):
        b.check(len(group))
        distinct = {profiles[w] for w in group}
        sizes = Counter(outcome for outcome, _ in distinct)
        pairs = (len(distinct) ** 2 - sum(n * n for n in sizes.values())) // 2
        return dict(profiles=len(distinct), outcomes=sorted(sizes), pairs=pairs)

    summary = counts(state)
    ranking = []
    for q, branches in moves.items():
        stats = {a: counts(child) for a, child in branches.items()}
        cut = summary['pairs'] - max(s['pairs'] for s in stats.values())
        ranking.append(dict(id=q, cut=cut, cost=questions[q].get('cost', 1),
                            risk=questions[q].get('risk'), branches=stats))
    ranking.sort(key=lambda t: (-Fraction(t['cut'], t['cost']), -(t['risk'] or 0), t['cost'], t['id']))
    return dict(summary, ranking=ranking, protected=excluded, unavailable=unavailable), moves


def _obstruction(state, outcomes, info, moves):
    left = min(state)
    right = min(w for w in state if outcomes[w] != outcomes[left])
    return dict(pair=[left, right], protected=info['protected'], unavailable=info['unavailable'],
                shared={q: next(a for a, child in branches.items() if child == state)
                        for q, branches in moves.items()}, path=[])


def _exact(m, root, initial, args, b):
    """Bellman recursion. At a mixed node, an admissible test must shrink every branch."""
    outcomes = m['worlds']
    memo = {}

    def visit(state):
        if state in memo:
            return memo[state][0]
        b.check(len(state))
        if len({outcomes[w] for w in state}) == 1:
            memo[state] = (0, None, {})
            return 0
        info, moves = initial if state == root else _rank(m, state, *args, b)
        best, choice, children = None, None, {}
        escape = None
        for row in info['ranking']:
            if not row['cut']:
                break
            q, worst = row['id'], 0
            for a, child in moves[q].items():
                value = visit(child)
                if value is None:
                    escape = (q, a, child)
                    break
                worst = max(worst, value)
            else:
                total = row['cost'] + worst
                if best is None or total < best:
                    best, choice, children = total, q, moves[q]
        if best is None:
            # A sample stuck path only. With parked questions, no single pair
            # need be indistinguishable at the root of every possible policy.
            children = escape or _obstruction(state, outcomes, info, moves)
        memo[state] = (best, choice, children)
        return best

    worst = visit(root)
    if worst is None:
        state, path = root, []
        while isinstance(memo[state][2], tuple):
            q, a, state = memo[state][2]
            path.append([q, a])
        return dict(status='blocked', obstruction=dict(memo[state][2], path=path))

    policy, queue, ids = {}, [root], {root: '0'}
    for state in queue:
        value, q, children = memo[state]
        b.check(len(state) + len(children))
        for child in children.values():
            if child not in ids:
                ids[child] = str(len(queue))
                queue.append(child)
        policy[ids[state]] = dict(worlds=sorted(state), outcomes=sorted({outcomes[w] for w in state}),
                                  next=q, after={a: ids[s] for a, s in children.items()}, worst_cost=value)
    return dict(status='ask', next=policy['0']['next'], worst_cost=worst, policy=policy)


def select(model, budget=None, *, mode='greedy', max_cost=None):
    """Return a single proposed question or next=None. See references/question-cost.md."""
    require(mode in ('greedy', 'exact'), 'mode 须为 greedy 或 exact')
    require(max_cost is None or type(max_cost) is int and max_cost >= 0, '成本上限须为非负整数')
    b = budget if budget is not None else Budget()
    empty = dict(mode=mode, next=None, worst_cost=None, ranking=[], policy={}, adopted=False, frozen=False)
    try:
        replies, active, held, domains = _prepare(model, b)
        outcomes = model['worlds']
        state = frozenset(outcomes)
        base = dict(empty, deferred=held, metric='cost' if 'cost_basis' in model else 'questions',
                    cost_basis=model.get('cost_basis'), outcomes=sorted(set(outcomes.values())))
        if len(base['outcomes']) == 1:
            return dict(base, status='same', worst_cost=0, pairs=0)
        parked = _protected(replies, held, state, b)
        args = replies, active, parked, domains
        info, moves = _rank(model, state, *args, b)
        base.update(info)
        if mode == 'exact':
            result = _exact(model, state, (info, moves), args, b)
            if result['status'] == 'ask' and max_cost is not None and result['worst_cost'] > max_cost:
                return dict(base, status='unknown', reason='最坏总成本超过上限',
                            minimum_required=result['worst_cost'])
            return dict(base, **result)
        for row in info['ranking']:
            if row['cut'] and (max_cost is None or row['cost'] <= max_cost):
                return dict(base, status='ask', next=row['id'])
        if any(row['cut'] for row in info['ranking']):
            return dict(base, status='unknown', reason='能保证有进展的题都超过单题上限')
        return dict(base, status='blocked', obstruction=_obstruction(state, outcomes, info, moves))
    except (Limit, RecursionError):
        return dict(empty, status='unknown', reason='候选或策略搜索超限，未完成比较')


def after_reply(model, question, reply, budget=None):
    """Filter on a verified label. No fallback for new rules, deferral or unknown replies."""
    report = select(model, budget)
    if report['status'] == 'unknown':
        return report
    row = next((r for r in report['ranking'] if r['id'] == question and r['cut']), None)
    if not row or not label(reply) or reply not in row['branches']:
        return dict(status='review', next=None, reason='请核对问题、答复与版本，保留原候选')
    table = model['questions'][question]['replies']
    keep = [w for w in model['worlds'] if reply in table[w]]
    updated = dict(model, worlds={w: model['worlds'][w] for w in keep}, questions={
        q: dict(t, replies={w: list(t['replies'][w]) for w in keep})
        for q, t in model['questions'].items()})
    left = set(keep)
    for item in updated['questions'].values():
        if 'one_per' in item:
            item['one_per'] = {w: item['one_per'][w] for w in keep}
        if 'domains' in item:
            item['domains'] = [sorted(part) for group in item['domains'] if (part := left.intersection(group))]
    return dict(status='continue', model=updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path)
    parser.add_argument('--mode', choices=('greedy', 'exact'), default='greedy')
    parser.add_argument('--max-cost', type=int)
    parser.add_argument('--work', type=int, default=150000)
    parser.add_argument('--ms', type=int, default=6000)
    args = parser.parse_args()
    result = select(read(args.model), Budget(args.work, args.ms), mode=args.mode, max_cost=args.max_cost)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 3 if result['status'] == 'unknown' else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, TypeError, OSError, KeyError, RecursionError) as exc:
        print('输入无效', exc, file=sys.stderr)
        sys.exit(2)
