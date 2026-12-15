"""Optional, exact readings of one audited machine, never evidence of intent.

Only successful actions count. Try one history predicate or its complement,
optionally joined to one visible literal by AND or OR. The search is partial:
count thresholds run from 1 to min(size, 8) - 1, periods from 2 to min(size, 8).
"""
from collections import Counter, deque
from itertools import permutations

from learn_rules import permitted
from memory_behavior import next_memory
from premises import after


def _reachable(m, machine, budget):
    """Share the same reachable (facts, memory) graph across all readings."""
    start = frozenset(m['initial']), 0
    graph, queue = {start: None}, deque([start])
    outcomes, events = {}, set()
    actions = sorted(m['actions'].items())
    while queue:
        state, memory = node = queue.popleft()
        budget.check(1 + len(actions) + len(machine['features']))
        decision, edges = None, []
        for a, row in actions:
            if not permitted(row, state):
                continue
            if a == machine['target']:
                bits = ''.join('1' if f in state else '0' for f in machine['features'])
                ok = machine['allow'][bits][memory]
                outcomes.setdefault(bits, set()).add(ok)
                decision = bits, ok
                if not ok:
                    continue
            nxt = after(row, state), next_memory(machine, a, state, memory)
            edges.append((a, nxt))
            events.add(a)
            if nxt not in graph:
                graph[nxt] = None
                queue.append(nxt)
        graph[node] = decision, edges
    split = next((b for b, values in outcomes.items() if len(values) == 2), None)
    return start, graph, sorted(events), split


def _templates(events, size):
    for n in range(1, size):
        for a in events:
            yield dict(kind='count', event=a, n=n), n
    for a in events:
        yield dict(kind='last', event=a), 1
    for a, b in permutations(events, 2):
        yield dict(kind='since', event=a, reset=b), 1
    for period in range(2, size + 1):
        for a in events:
            # Even and odd are complements. One test covers both.
            for r in ([1] if period == 2 else range(period)):
                yield dict(kind='modulo', event=a, period=period, remainder=r), r
    for a, b in permutations(events, 2):
        yield dict(kind='ordered', event=a, then=b), 2
    for n in range(2, size):
        for a, b in permutations(events, 2):
            yield dict(kind='reset_count', event=a, n=n, reset=b), n


def _advance(t, q, a):
    hit = a == t['event']
    if t['kind'] == 'last':
        return int(hit)
    if t['kind'] == 'ordered':
        return q + int((q == 0 and hit) or (q == 1 and a == t['then']))
    if a == t.get('reset'):
        return 0
    if not hit:
        return q
    if t['kind'] == 'modulo':
        return (q + 1) % t['period']
    return min(q + 1, t.get('n', 1))


def _prove(start, graph, split, features, template, goal, budget):
    """Check the product, including different histories at the same graph node.

    All denials are self-loops in both readings. Agreement at every reachable
    decision therefore implies agreement on every trace, by induction.
    """
    seen, queue = {(start, 0)}, deque([(start, 0)])
    table = {}
    while queue:
        node, q = queue.popleft()
        decision, edges = graph[node]
        budget.check(1 + len(edges))
        if decision is not None:
            bits, ok = decision
            if table.setdefault((bits, q == goal), ok) != ok:
                return None
        for a, nxt in edges:
            pair = nxt, _advance(template, q, a)
            if pair not in seen:
                seen.add(pair)
                queue.append(pair)

    # At split, both decisions occur with identical visible inputs. Any
    # possible feature must be neutral there, so the polarity is forced.
    negated = table[split, False]
    result = dict(template, negated=negated, product_states=len(seen))
    budget.check(1 + len(table))
    errors = {ok for (_, value), ok in table.items() if (value != negated) != ok}
    if not errors:
        return result
    if len(errors) == 2:
        return None
    # OR can only add permissions, AND can only remove them.
    use_or = True in errors
    for i, field in enumerate(features):
        budget.check(1 + len(table))
        override = '0' if split[i] == '1' else '1'
        if all((use_or if bits[i] == override else value != negated) == ok
               for (bits, value), ok in table.items()):
            return dict(result, join='or' if use_or else 'and',
                        literal=field if (override == '1') == use_or else '!' + field)
    return None


def _say(m, target, t):
    actions = Counter(row['text'] for row in m['actions'].values())
    facts = Counter(m['facts'].values())

    def label(key, text, counts):
        return '“' + text + '”' + (f'（{key}）' if counts[text] > 1 else '')

    def action(a):
        return label(a, m['actions'][a]['text'], actions)

    def fact(lit):
        key = lit.removeprefix('!')
        return label(key, m['facts'][key], facts) + ('不成立' if lit.startswith('!') else '成立')

    a, kind, negated = action(t['event']), t['kind'], t['negated']
    if kind == 'last':
        text = '最近一次成功的操作是' + a
    elif kind == 'since':
        text = a + '已成功过，且在最近一次成功后' + action(t['reset']) + '还未成功过'
    elif kind == 'ordered':
        text = '曾先成功执行' + a + '，再成功执行' + action(t['then']) + '（中间可以有其他操作）'
    elif kind == 'modulo':
        text = a + '累计成功的次数'
        if t['period'] == 2:
            text += '为偶数（含 0 次）' if negated else '为奇数'
            negated = False
        else:
            text += f"除以 {t['period']} 余 {t['remainder']}"
    else:
        if t['n'] == 1:
            text = a + ('还未成功过' if negated else '已成功过')
        else:
            text = a + '累计成功' + ('不足' if negated else '至少') + f" {t['n']} 次"
        negated = False
        if kind == 'reset_count':
            text += '（每次成功执行' + action(t['reset']) + '后清零）'
    if negated:
        text = '不满足「' + text + '」'
    if 'join' in t:
        text = fact(t['literal']) + ('或' if t['join'] == 'or' else '且') + '「' + text + '」'
    required = m['actions'][target].get('requires', [])
    if required:
        text = '且'.join(map(fact, required)) + '，并且满足「' + text + '」'
    return '按此候选，允许' + action(target) + '的充要条件是' + text + '。'


def names(m, machine, budget, *, limit=5):
    """Return up to limit proved readings. Skip guards explainable by fields alone."""
    if limit <= 0 or machine['size'] < 2:
        return []
    start, graph, events, split = _reachable(m, machine, budget)
    if split is None:
        return []
    readings = []
    for template, goal in _templates(events, min(machine['size'], 8)):
        result = _prove(start, graph, split, machine['features'], template, goal, budget)
        if result is not None:
            budget.check(1 + len(m['actions']) + len(m['facts']))
            result['say'] = _say(m, machine['target'], result)
            readings.append(result)
            if len(readings) == limit:
                break
    budget.check()
    return readings
