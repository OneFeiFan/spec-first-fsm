"""Successful histories, conflicting outcomes and independent lower bounds on hidden memory."""
from itertools import combinations
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from learn_rules import after, permitted, target_of
from spec_only import require


def project(features, state):
    return ''.join('1' if k in state else '0' for k in features)


def histories(m, b, *, updates=()):
    """Use exactly the known target outcomes, including implicit interior successes."""
    target = target_of(m, b)
    require(isinstance(updates, (list, tuple)) and all(type(f) is str and f in m['facts'] for f in updates)
            and len(set(updates)) == len(updates), '用于更新记忆的字段不可重复或超出事实范围')
    updates = sorted(updates)
    fields = sorted(m['actions'][target].get('test', m['facts']))
    issues, skipped, data = [], [], []
    assumed = [e['id'] for e in m['examples'] if e['status'] == 'assumed']
    for e in m['examples']:
        if e['status'] != 'given':
            continue
        facts = frozenset(m['initial'])
        for n, name in enumerate(e['trace']):
            b.check(1 + len(facts))
            action = m['actions'][name]
            ok = n < len(e['trace']) - 1 or e['allow']
            ready = permitted(action, facts)
            if name == target or ok != ready:
                b.check(n + 1)
                row = dict(id=e['id'], step=n, action=name, allow=ok, facts=sorted(facts),
                           quote=e['quote'], prefix=e['trace'][:n])
                if name == target and ready:
                    data.append(dict(row, bits=project(fields, facts)))
                elif ready != ok:
                    issues.append(dict(row, reason='固定动作或硬前提与历史冲突'))
                    break
                else:
                    skipped.append(dict(row, reason='硬前提已经足以拒绝'))
            if ok:
                facts = after(action, facts)
    # Prefix nodes are needed only up to each target decision. Do not
    # constrain the state after the last observed success on its own.
    paths = [()]
    ids, edges, labels = {(): 0}, [{}], [{}]
    for j, row in enumerate(data):
        path = ()
        for event in row['prefix']:
            b.check(len(path) + 1)
            nxt = path + (event,)
            if nxt not in ids:
                ids[nxt] = len(paths)
                paths.append(nxt)
                edges[ids[path]][event] = ids[nxt]
                edges.append({})
                labels.append({})
            path = nxt
        node = ids[path]
        row['node'] = node
        other = labels[node].get(row['bits'])
        if other is not None and data[other]['allow'] != row['allow']:
            issues.append(dict(reason='同一起点、完全相同的成功经过出现相反结果。核对角色、版本或随机性',
                               observations=[other, j]))
        labels[node][row['bits']] = j
    current = {0: frozenset(m['initial'])}
    prior = []
    for i, follow in enumerate(edges):
        state = current.pop(i)
        b.check(1 + len(updates) + len(follow) * len(state))
        prior.append(project(updates, state))
        for name, nxt in follow.items():
            current[nxt] = after(m['actions'][name], state)
    return dict(target=target, features=fields, observations=data, skipped=skipped,
                update_fields=updates, update_before=prior,
                assumptions=assumed, issues=issues, prefixes=list(map(list, paths)), edges=edges, labels=labels)


def incompatible(h, b, *, limit=250):
    """Pair witnesses by backwards propagation along the same successful suffix.

    Different exposed facts at two nodes do not by themselves imply a
    different memory. At the final decision the projected fields must agree.
    """
    n = len(h['prefixes'])
    if n > limit:
        return dict(available=False, reason='历史前缀超过两两比较范围', lower=1)
    order = sorted(range(n), key=lambda i: -len(h['prefixes'][i]))
    edges, labels, obs = h['edges'], h['labels'], h['observations']
    table, conflicts = {}, [set() for _ in order]
    # Children strictly follow both parents in the trie, so the larger
    # parent depth only affects scheduling, not the fixed point.
    for i, j in combinations(order, 2):
        b.check(1 + len(labels[i]) + len(edges[i]))
        options = []
        for bits in sorted(labels[i].keys() & labels[j].keys()):
            x, y = labels[i][bits], labels[j][bits]
            if obs[x]['allow'] != obs[y]['allow']:
                options.append(([], [x, y]))
        for a in sorted(edges[i].keys() & edges[j].keys()):
            if h['update_before'][i] != h['update_before'][j]:
                continue
            x, y = edges[i][a], edges[j][a]
            witness = table.get((x, y))
            if witness is not None:
                suffix, leaf = witness
                b.check(1 + len(suffix))
                options.append(([a] + suffix, leaf))
        if options:
            seq, leaf = min(options, key=lambda pair: (len(pair[0]), pair[0]))
            table[i, j] = seq, leaf
            table[j, i] = seq, leaf[::-1]
            conflicts[i].add(j)
            conflicts[j].add(i)
    # A clique is a certificate, not necessarily the strongest possible bound.
    by_degree = sorted(range(n), key=lambda i: (-len(conflicts[i]), i))
    clique = [0]
    for seed in by_degree:
        b.check(1 + len(conflicts[seed]))
        group = [seed]
        for i in by_degree:
            b.check(len(group))
            if all(i in conflicts[k] for k in group):
                group.append(i)
        if len(group) > len(clique):
            clique = group
        if len(clique) >= 10:
            break
    certificate = []
    clique.sort()
    for i, j in combinations(clique, 2):
        moves, pair = table[i, j]
        left, right = (obs[k] for k in pair)
        require(left['bits'] == right['bits'] and left['allow'] != right['allow'] and
                left['prefix'] == h['prefixes'][i] + moves and right['prefix'] == h['prefixes'][j] + moves,
                '后缀见证不能重放')
        certificate.append(dict(nodes=[i, j], suffix=moves, observations=pair))
    return dict(available=True, lower=len(clique), different=clique, witnesses=certificate,
                pairs=len(table) // 2)


def missing_facts(m, h, b):
    """Minimum added *declared* fields that can separate observations without new memory."""
    obs = h['observations']
    left = sorted(m['facts'].keys() - set(h['features']))
    conflicts = []
    for (i, x), (j, y) in combinations(enumerate(obs), 2):
        b.check(1 + len(left))
        if x['bits'] == y['bits'] and x['allow'] != y['allow']:
            diff = (set(x['facts']) ^ set(y['facts'])) & set(left)
            if not diff:
                return dict(possible=False, same_facts=[i, j],
                            reason='全部已列事实相同，仍然有相反结果')
            conflicts.append(diff)
    if not conflicts:
        return dict(possible=True, minimum=[[]])
    for n in range(1, len(left) + 1):
        out = []
        for cols in combinations(left, n):
            b.check(1 + len(conflicts) * n)
            if all(not row.isdisjoint(cols) for row in conflicts):
                out.append(list(cols))
        if out:
            return dict(possible=True, minimum=out)
    raise ValueError('现有字段的差异没有覆盖冲突')
