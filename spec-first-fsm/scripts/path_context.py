"""Compare a finite sample of complete traces to a graph that reuses action labels."""
from collections import defaultdict, deque

from spec_only import keys, label, require


def _traces(raw, kind):
    require(isinstance(raw, list), f'{kind}需要路径列表')
    for path in raw:
        require(isinstance(path, list) and path and all(map(label, path)), f'{kind}须给出非空的完整动作序列')
    return sorted(set(map(tuple, raw)))


def _size(edges, starts, ends):
    # Every edge is on a sampled successful trace, so every cycle here is productive.
    incoming = {v:0 for v in edges}
    for nexts in edges.values():
        for end in nexts:
            incoming[end] += 1
    ready = deque(v for v in incoming if not incoming[v])
    counts = {v:int(v in starts) for v in edges}
    visited = 0
    while ready:
        v = ready.popleft()
        visited += 1
        for w in edges[v]:
            counts[w] += counts[v]
            incoming[w] -= 1
            if not incoming[w]:
                ready.append(w)
    return sum(counts[v] for v in ends) if visited == len(edges) else None


def _shortest(edges, starts, ends, listed):
    # Prefix automaton of all listed words, plus an absorbing 'not listed' state.
    trie, terminal = [{}], set()
    for seq in listed:
        point = 0
        for token in seq:
            if token not in trie[point]:
                trie[point][token] = len(trie)
                trie.append({})
            point = trie[point][token]
        terminal.add(point)
    parents = {}
    queue = deque()
    for start in sorted(starts):
        key = (start, trie[0][start])
        parents[key] = None
        queue.append(key)
    while queue:
        state = queue.popleft()
        v, node = state
        if v in ends and node not in terminal:
            trace = []
            while state is not None:
                trace.append(state[0])
                state = parents[state]
            return tuple(reversed(trace))
        for w in sorted(edges[v]):
            point = trie[node].get(w) if node is not None else None
            key = (w, point)
            if key not in parents:
                parents[key] = state
                queue.append(key)
    return None


def _deviation(path, observed):
    # Locate the first unsupported continuation, including an early stop.
    possible = [p for p in observed if p[0] == path[0]]
    for i in range(1,len(path)+1):
        step = path[i] if i < len(path) else None
        keep = [p for p in possible if (p[i] if i < len(p) else None) == step]
        if not keep:
            for donor in observed:
                for j, v in enumerate(donor):
                    if v == path[i-1] and (donor[j+1] if j+1 < len(donor) else None) == step:
                        return dict(at=i-1, step=step, original=list(possible[0]),
                                    donor=list(donor), donor_at=j)
            raise ValueError('额外走法缺少可追溯来源')
        possible = keep
    raise ValueError('额外走法已在样例中')


def infer(source, spec):
    """Return the shortest unlisted trace, never infer permission from absence."""
    keys(spec, 'anchor examples', 'excluded')
    anchor = spec['anchor']
    require(label(anchor) and anchor in source, '路径需要原话线索')
    observed = _traces(spec['examples'],'样例')
    denied = _traces(spec.get('excluded', []),'排除项')
    require(observed and not set(observed).intersection(denied), '需要可行样例，不能同时要求和排除同一次经历')
    require(sum(map(len, observed+denied)) <= 2048, '请聚焦一个交接点，动作总数不超过 2048')
    edges, starts, ends = defaultdict(set), set(), set()
    for path in observed:
        starts.add(path[0])
        ends.add(path[-1])
        edges[path[-1]]
        for a, b in zip(path, path[1:]):
            edges[a].add(b)

    def matches(seq):
        return seq[0] in starts and seq[-1] in ends and all(
            b in edges.get(a, ()) for a,b in zip(seq,seq[1:]))

    blocked = sorted(filter(matches,denied), key=lambda t:(len(t),t))
    total = _size(edges, starts, ends)
    new = _shortest(edges, starts, ends, observed+denied)
    report = dict(assumed=True, adopted=False, anchor=anchor, observed=len(observed), nodes=len(edges),
                  graph_paths=total, unbounded=total is None, excluded_matches=len(blocked))
    count = '可重复绕行，走法没有有限上限' if total is None else f'共 {total} 种走法'
    lead = f'从 {len(observed)} 条完整经历出发，假设同名动作处可以任意接续，{count}。'
    if blocked:
        focus = blocked[0]
        state, note = 'conflict', '即使已排除这条走法，合并图仍会放行。先保留来路或检查是否真能合并。'
    elif new is not None:
        focus = new
        state, note = 'ask', '这条走法来自拼接，样例没说它能不能办。先核实实际条件。'
    else:
        return dict(report, status='review', note=lead+'本次合并没有增加未列出的走法。')
    point = _deviation(focus, observed)
    if blocked:
        report['minimum_suffix'] = _context_needed(observed, blocked)
        note += f"仅在连续回看动作的做法中，要排除已列禁例，连当前动作至少要看 {report['minimum_suffix']} 步。"
    else:
        crossings = report['crossings'] = _crossings(observed,denied)
        other = next((x for x in crossings['candidates'] if tuple(x['path']) != focus), None)
        if other:
            note += '另有「'+' → '.join(other['path'])+'」，须独立核对。'
        if not crossings['exhausted']:
            note += '补充的单次拼接只列出一部分。'
    return dict(report, status=state, path=list(focus), deviation=point,
                note=lead+'例如「'+' → '.join(focus)+'」。'+note)


def _crossings(observed, denied):
    # Additional local examples, independent of the exact shortest-path result.
    seen = set(observed).union(denied)
    by_action = defaultdict(list)
    for p, trace in enumerate(observed):
        for i, label_ in enumerate(trace):
            by_action[label_].append((p,i))
    proposals, remaining = [], 8192
    for points in by_action.values():
        for u, (p, i) in enumerate(points):
            for q, j in points[u+1:]:
                remaining -= 1
                if remaining < 0 or len(proposals) >= 24:
                    return dict(exhausted=False, candidates=proposals)
                for left, x, right, y in ((p,i,q,j), (q,j,p,i)):
                    mixed = observed[left][:x+1] + observed[right][y+1:]
                    if mixed in seen:
                        continue
                    if len(proposals) == 24:
                        return dict(exhausted=False, candidates=proposals)
                    seen.add(mixed)
                    proposals.append(dict(path=list(mixed), at=x, original=list(observed[left]),
                                          donor=list(observed[right]), donor_at=y))
    return dict(exhausted=True, candidates=proposals)


def _context_needed(observed, denied):
    # k includes the current action. Before k actions the start boundary is visible.
    def admits(k):
        transitions = set()
        for trace in observed:
            for i in range(len(trace)+1):
                transitions.add((trace[max(0,i-k):i], trace[i] if i < len(trace) else None))
        return any(all((seq[max(0,i-k):i], seq[i] if i < len(seq) else None) in transitions
                       for i in range(len(seq)+1)) for seq in denied)

    lo, hi = 1, max(map(len,observed))+1
    while hi-lo > 1:
        k = (lo+hi)//2
        if admits(k):
            lo = k
        else:
            hi = k
    return hi
