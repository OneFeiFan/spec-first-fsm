"""Exact finite question policies with a bounded number of missing records."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from premises import Budget, Limit
from question_cost import _obstruction, _prepare, _protected, _rank
from spec_only import label, require


def _plan(model, root, initial, replies, active, parked, domains, fallible, failures, b):
    """A successful test has a shared reply forever after, so only misses need tracking."""
    outcomes = model['worlds']
    memo = {}

    def visit(state):
        if state in memo:
            return memo[state][0]
        worlds, missed = state
        b.check(len(worlds))
        if len({outcomes[w] for w in worlds}) == 1:
            memo[state] = (0, None, {})
            return 0
        if state == root:
            info, moves = initial
        else:
            b.check(len(active))
            available = [q for q in active if q not in missed]
            info, moves = _rank(model, worlds, replies, available, parked, domains, b)

        best, choice, children = None, None, {}
        escape = None
        for row in info['ranking']:
            # A universal *ordinary* reply can leave both worlds and misses
            # unchanged. Such a test can always be skipped at positive cost.
            if not row['cut']:
                break
            if best is not None and row['cost'] >= best:
                continue
            q = row['id']
            b.check(1 + len(moves[q]))
            branches = {}
            if q in fallible and len(missed) < failures:
                # None cannot collide with an ordinary (text) reply.
                branches[None] = (worlds, missed | {q})
            branches.update({a: (group, missed) for a, group in moves[q].items()})
            worst = 0
            for answer, child in branches.items():
                value = visit(child)
                if value is None:
                    escape = (q, answer, child)
                    break
                worst = max(worst, value)
            else:
                total = row['cost'] + worst
                if best is None or total < best:
                    best, choice, children = total, q, branches
        if best is None:
            children = escape or _obstruction(worlds, outcomes, info, moves)
        memo[state] = (best, choice, children)
        return best

    worst = visit(root)
    if worst is None:
        state, path = root, []
        while isinstance(memo[state][2], tuple):
            q, answer, state = memo[state][2]
            path.append([q, answer])
        return dict(status='blocked', reason='存在无法保证区分结果的分支',
                    obstruction=dict(memo[state][2], path=path))

    policy, queue, ids = {}, [root], {root: '0'}
    for state in queue:
        worlds, _ = state
        value, q, children = memo[state]
        b.check(len(worlds) + len(children))
        for child in children.values():
            if child not in ids:
                ids[child] = str(len(queue))
                queue.append(child)
        policy[ids[state]] = dict(worlds=sorted(worlds), outcomes=sorted({outcomes[w] for w in worlds}),
                                  next=q, after={a: ids[s] for a, s in children.items() if a is not None},
                                  missing=ids[children[None]] if None in children else None, worst_cost=value)
    return dict(status='ask', next=policy['0']['next'], worst_cost=worst, policy=policy)


def select(model, budget=None, *, fallible, failures=1, max_cost=None):
    """Allow up to failures misses among fallible IDs. Every attempt costs the full amount."""
    require(isinstance(fallible, list), 'fallible 须为题号列表')
    require(type(failures) is int and failures >= 0, '查不到的次数上限须为非负整数')
    require(max_cost is None or type(max_cost) is int and max_cost >= 0, '成本上限须为非负整数')
    b = budget if budget is not None else Budget()
    empty = dict(mode='exact', next=None, worst_cost=None, ranking=[], policy={}, adopted=False, frozen=False)
    try:
        replies, active, held, domains = _prepare(model, b)
        b.check(len(fallible))
        require(all(label(q) and q in replies for q in fallible) and len(set(fallible)) == len(fallible),
                'fallible 中有未知或重复的题号')
        outcomes = model['worlds']
        base = dict(empty, deferred=held, metric='cost' if 'cost_basis' in model else 'questions',
                    cost_basis=model.get('cost_basis'), outcomes=sorted(set(outcomes.values())),
                    fallible=sorted(fallible), failures=failures)
        if len(base['outcomes']) == 1:
            return dict(base, status='same', worst_cost=0, pairs=0)

        worlds = frozenset(outcomes)
        parked = _protected(replies, held, worlds, b)
        initial = _rank(model, worlds, replies, active, parked, domains, b)
        base.update(initial[0])
        result = _plan(model, (worlds, frozenset()), initial, replies, active, parked, domains,
                       frozenset(fallible), failures, b)
        if result['status'] == 'ask' and max_cost is not None and result['worst_cost'] > max_cost:
            return dict(base, status='unknown', reason='最坏总成本超过上限',
                        minimum_required=result['worst_cost'])
        return dict(base, **result)
    except (Limit, RecursionError):
        return dict(empty, status='unknown', reason='候选或策略搜索超限，未完成比较')
