"""Find a first loss of every completion route for one outstanding promise.

An independent monitor records the first trigger. The process cannot discharge
the obligation by clearing its own bookkeeping flag. Only an explicit finish
event counts. No fairness, liveness or approval follows from a remaining path.
"""
import argparse
from collections import deque, defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read, sha
from correction_sets import enumerate_corrections
from learn_rules import check_quote
from loss_rules import compile_model, follow
from premises import Budget, Limit
from spec_only import digest, require, keys, label


def prepare(m, budget):
    keys(m, 'source facts initial actions agency promise')
    base = {k: m[k] for k in ('source', 'facts', 'initial', 'actions')}
    operations, _, _, initial = compile_model(dict(base, observations=[]), False)
    require(all(label(k) for k in operations), '动作缺少编号')
    p = m['promise']
    keys(p, 'trigger finish say quote basis')
    require(isinstance(p['finish'], list) and p['finish'] and len(set(p['finish'])) == len(p['finish'])
            and set(p['finish']) <= set(operations) and p['trigger'] in operations
            and p['trigger'] not in p['finish'], '承诺和兑现要分开，各引用已有动作')
    require(label(p['say']) and label(p['quote']) and p['quote'] in m['source']
            and p['basis'] in ('given', 'proposed'), '给出承诺、出处和确定程度')
    if p['basis'] == 'given':
        check_quote(m['source'], p['quote'], budget)
    roles = m['agency']
    require(isinstance(roles, dict) and roles.keys() == operations.keys()
            and set(roles.values()) <= {'local', 'joint', 'external'}, '每一步须说明能否自行决定')
    return operations, initial, p['trigger'], frozenset(p['finish'])


def prefix(node, parent):
    steps = []
    while parent[node] is not None:
        node, a = parent[node]
        steps.append(a)
    return steps[::-1]


def construct(operations, initial, trigger, finishes, b, cap):
    """States are (outstanding, facts). None is the first actual completion."""
    root = False, initial
    queue = deque([root])
    parent, graph, starts, overlaps = {root: None}, {}, {}, []
    while queue:
        current = queue.popleft()
        active, facts = current
        b.check(len(operations) + 1)
        graph[current] = {}
        for a, op in sorted(operations.items()):
            enabled, post = follow((), op, facts)
            if not enabled:
                continue
            if active and a == trigger:
                overlaps.append(dict(prefix=prefix(current, parent), second=a, before=sorted(facts)))
                continue
            if active and a in finishes:
                graph[current][a] = None
                continue
            nxt = active or a == trigger, post
            graph[current][a] = nxt
            if a == trigger and nxt not in starts:
                starts[nxt] = prefix(current, parent) + [a]
            if nxt not in parent:
                if len(parent) >= cap:
                    raise Limit('已达承诺监测状态上限')
                parent[nxt] = current, a
                queue.append(nxt)
    return graph, parent, starts, overlaps


def continuation(graph, b):
    """Shortest suffix to a real completion for every live outstanding state."""
    reverse = defaultdict(list)
    for node, moves in graph.items():
        if node[0]:
            b.check(1 + len(moves))
            for a, dest in moves.items():
                reverse[dest].append((node, a))
    live, todo = {None: None}, deque([None])
    while todo:
        nxt = todo.popleft()
        b.check(1 + len(reverse[nxt]))
        for prev, a in reverse[nxt]:
            if prev not in live:
                live[prev] = a, nxt
                todo.append(prev)
    return live


def suffix(node, live):
    actions = []
    while node is not None:
        a, node = live[node]
        actions.append(a)
    return actions


def regress(seq, operations, b):
    """Exact weakest precondition to execute this *particular* STRIPS sequence."""
    required, forbidden = set(), set()
    for a in reversed(seq):
        plus, minus, sets, clears = operations[a]
        b.check(len(required) + len(forbidden) + 1)
        require(not required & clears and not forbidden & sets, '见证动作破坏了后续所需条件')
        required = (required - sets) | plus
        forbidden = (forbidden - clears) | minus
        require(not required & forbidden, '见证路径要求同一事实同时为真和为假')
    return required, forbidden


def one_route(graph, start, enabled, b):
    """BFS restricted to a constant set of available operations after acceptance."""
    prior, queue = {start: None}, deque([start])
    while queue:
        pos = queue.popleft()
        b.check(1 + len(graph[pos]))
        for a, nxt in graph[pos].items():
            if a not in enabled:
                continue
            if nxt is None:
                return prefix(pos, prior) + [a], len(prior)
            if nxt not in prior:
                prior[nxt] = pos, a
                queue.append(nxt)
    return None, len(prior)


def cuts(graph, start, available, b, limit):
    """Enumerate action sets whose joint permanent loss prevents completion.

    Feasibility for this oracle means 'the rest cannot deliver'. Removing
    additional choices preserves it. Never use this polarity to infer a win
    against an adversary.
    """
    def no_route(kept):
        route, count = one_route(graph, start, kept, b)
        if route is None:
            return True, dict(visited=count)
        return False, dict(finish=route)

    report = enumerate_corrections(dict.fromkeys(sorted(available), 1), no_route, b, limit=limit)
    return dict(complete=report['complete'], calls=report['calls'],
                reason=report.get('reason'),
                avoid_losing=[dict(together=r['drop'], no_route=r['witness'],
                                  recover_one={a: e['finish'] for a, e in r['restore_conflicts'].items()})
                              for r in report['repairs']])


def preparation(graph, start, event, live, b):
    """A detour delaying the event. A different order is not the same appointment."""
    prior, todo = {start: None}, deque([start])
    while todo:
        st = todo.popleft()
        b.check(1 + len(graph[st]))
        if event in graph[st] and graph[st][event] in live:
            return dict(first=prefix(st, prior), then=event, finish=suffix(graph[st][event], live))
        for a, nxt in graph[st].items():
            if a != event and nxt is not None and nxt in live and nxt not in prior:
                prior[nxt] = st, a
                todo.append(nxt)
    return None


def smallest_contrast(before, safe, b):
    """All minimum literal sets distinguishing this failure from enabled safe cases."""
    if not safe:
        return [[]]
    differences = [before ^ row for row in safe]
    fields = sorted(set().union(*differences))
    b.check(len(differences) + 1)
    for size in range(1, len(fields) + 1):
        solutions = []
        for chosen in combinations(fields, size):
            b.check(1 + len(safe) * size)
            if all(set(chosen) & d for d in differences):
                solutions.append([f if f in before else '!' + f for f in chosen])
        if solutions:
            return solutions
    raise ValueError('相同事实产生相反后果，请保留额外历史')


def lost_frontier(m, graph, parent, live, protected, kept, operations, b):
    safe, failures = defaultdict(list), []
    for node, edges in graph.items():
        if not node[0] or node not in live:
            continue
        b.check(len(edges) + 1)
        for a, dest in edges.items():
            if dest in live:
                safe[a].append(node[1])
            else:
                failures.append((node, a, dest))
    reports = []
    for node, event, lost in failures:
        before, after = node[1], lost[1]
        secured = node in kept
        alternative = suffix(node, protected if secured else live)
        need, ban = regress(alternative, operations, b)
        require(need <= before and not ban & before and (need - after or ban & after),
                '回溯没有区分原先可行的方案和失去出路的状态')
        detour = preparation(kept, node, event, protected, b) if secured else preparation(graph, node, event, live, b)
        if detour is not None:
            detour['outside'] = [a for a in detour['first'] if m['agency'][a] != 'local']
            detour['under_supervisor'] = secured
        reports.append(dict(
            prefix=prefix(node, parent), before=sorted(before), event=event, actor=m['agency'][event],
            after=sorted(after), alternative=alternative, protected_start=secured,
            prerequisite=dict(needs=sorted(need), unless=sorted(ban)),
            no_longer_true=sorted(need - after), now_true=sorted(ban & after),
            minimum_tests=smallest_contrast(before, safe[event], b),
            safe_contexts=len(safe[event]), preparation=detour))
    return sorted(reports, key=lambda r: (len(r['prefix']), r['prefix'], r['event']))


def nonblocking(graph, agency, b):
    """Largest outstanding subset closed for external events and coaccessible.

    Joint events can be vetoed, never forced. An existential completion can use
    them. This does not guarantee that anyone will actually take any step.
    """
    winning = {s for s in graph if s[0]}
    why = {}
    level = 0
    while True:
        level += 1
        prior = winning | {None}
        b.check(len(graph) + 1)
        blocked = {}
        restricted = {}
        for s in graph:
            if s not in winning:
                continue
            b.check(1 + len(graph[s]))
            for a, end in graph[s].items():
                if end not in prior and agency[a] == 'external':
                    blocked[s] = dict(round=level, reason='external', event=a, after=sorted(end[1]))
                    break
            if s not in blocked:
                restricted[s] = {a: t for a, t in graph[s].items() if t in prior}
        live = continuation(restricted, b)
        for s in restricted:
            if s not in live:
                blocked[s] = dict(round=level, reason='no_remaining_path')
        if not blocked:
            require(set(live) == prior, '剩余图缺少兑现路径')
            return live, restricted, why
        why.update(blocked)
        winning -= blocked.keys()


def before_commitment(graph, root, trigger, good, agency, b):
    """Uncontrollable predecessors of unsafe entries, before a promise exists.

    Refusing every trigger is a vacuous repair. Also require at least one
    actual entry reachable from the initial state after restricting the graph.
    """
    back = defaultdict(list)
    danger = {s for s in graph if s[0] and s not in good}
    todo = deque(s for s in graph if s in danger)
    for s, moves in graph.items():
        if s[0]:
            continue
        b.check(len(moves) + 1)
        for a, t in moves.items():
            if agency[a] == 'external':
                back[t].append((s, a))
    leads = {}
    while todo:
        t = todo.popleft()
        b.check(1 + len(back[t]))
        for s, a in back[t]:
            if s not in danger:
                danger.add(s)
                leads[s] = a, t
                todo.append(s)
    if root in danger:
        path = []
        s = root
        while s in leads:
            a, s = leads[s]
            path.append(a)
        return dict(status='external_path', path=path, unsafe_start=sorted(s[1])), {}
    retained = {}
    queue, parents = deque([root]), {root: None}
    bans, entries = [], []
    while queue:
        s = queue.popleft()
        retained[s] = {}
        b.check(len(graph[s]) + 1)
        for a, t in graph[s].items():
            if t in danger:
                require(agency[a] != 'external', '不能阻止外部动作')
                bans.append(dict(state=sorted(s[1]), event=a, prefix=prefix(s, parents)))
                continue
            retained[s][a] = t
            if a == trigger:
                entries.append(dict(steps=prefix(s, parents) + [a], pending=sorted(t[1])))
            elif t not in parents:
                parents[t] = s, a
                queue.append(t)
    return dict(status='candidate' if entries else 'no_admission', entries=entries, would_veto=bans), retained


def preplan(graph, node, trigger, good, b):
    """Optional preparation before accepting. Existence does not give control."""
    prior, queue = {node: None}, deque([node])
    while queue:
        s = queue.popleft()
        b.check(1 + len(graph[s]))
        if s != node and trigger in graph[s] and graph[s][trigger] in good:
            return prefix(s, prior)
        for a, t in graph[s].items():
            if a != trigger and t not in prior:
                prior[t] = s, a
                queue.append(t)
    return None


def entry_review(graph, parent, trigger, live, protected, why, agency, prior, b):
    entries = [(node, edges[trigger]) for node, edges in graph.items()
               if not node[0] and trigger in edges]
    possible = [node[1] for node, target in entries if target in protected]
    trials = []
    for node, dest in entries:
        b.check()
        item = dict(prefix=prefix(node, parent), before=sorted(node[1]), after=sorted(dest[1]),
                    possible=dest in live, preserve=dest in protected)
        if dest in protected:
            item['example'] = suffix(dest, protected)
        else:
            steps = preplan(prior, node, trigger, protected, b) if node in prior else None
            item.update(reason=why[dest], minimum_tests=smallest_contrast(node[1], possible, b),
                        trial_before_trigger=steps,
                        depends_on=[a for a in steps or [] if agency[a] != 'local'])
        trials.append(item)
    return dict(entries=trials, source=agency[trigger],
                viable=len(possible), unviable=len(entries) - len(possible),
                external_bad_entry=agency[trigger] == 'external' and len(possible) != len(entries))


def verify_frontier(operations, initial, trigger, finish, evidence, b):
    """Replay separately, directly from positive and negative literals."""
    for item in evidence:
        state = set(initial)
        active = False
        for a in item['prefix']:
            b.check()
            needs, unless, adds, clears = operations[a]
            require(needs <= state and not state & unless, '到达阻碍的路径不能重放')
            require(not (active and a in finish | {trigger}), '前缀已经结束或包含重叠承诺')
            state = (state - clears) | adds
            active = active or a == trigger
        require(active and sorted(state) == item['before'], '阻碍起点与原始动作不符')
        alternatives = [([item['event']], item['after']), (item['alternative'], None)]
        if item['preparation']:
            p = item['preparation']
            alternatives.append((p['first'] + [p['then']] + p['finish'], None))
        for route, dead in alternatives:
            current = set(state)
            terminal = False
            for a in route:
                b.check()
                needs, unless, adds, clears = operations[a]
                require(not terminal and a != trigger and needs <= current and not current & unless,
                        '无法重放拟比较的办理顺序')
                current = (current - clears) | adds
                terminal = a in finish
            require(terminal if dead is None else not terminal and sorted(current) == dead,
                    '重放后果不同')


def solve(m, b, cap=4096, limit=16):
    require(type(cap) is int and cap > 0 and type(limit) is int and limit > 0, '状态与阻断组上限须为正整数')
    ops, initial, trigger, finishes = prepare(m, b)
    graph, parent, starts, overlaps = construct(ops, initial, trigger, finishes, b, cap)
    out = dict(input=digest(m), adopted=False, frozen=False, scope='第一笔承诺，单一对象，可观察的顺序原子动作',
               starts=len(starts), pre_states=sum(not n[0] for n in graph),
               pending_states=sum(n[0] for n in graph), basis=m['promise']['basis'],
               complete=False, tentative_actions=[],
               assumptions='动作、前提、结果、控制权和可观察性是建模假设。basis 只描述承诺来源。')
    for a, row in m['actions'].items():
        try:
            check_quote(m['source'], row['quote'], b)
        except ValueError:
            out['tentative_actions'].append(a)
    if overlaps:
        return dict(out, status='revise', reason='前一份尚未交付又能再次承诺。请分别建模每笔义务',
                    overlap=overlaps[0])
    if not starts:
        return dict(out, status='untriggered', reason='没有办法触发这份承诺。先查入口，不能用空前提通过验收')
    live = continuation(graph, b)
    protected, kept, why = nonblocking(graph, m['agency'], b)
    before, retained = before_commitment(graph, (False, initial), trigger, protected, m['agency'], b)
    frontier = lost_frontier(m, graph, parent, live, protected, kept, ops, b)
    verify_frontier(ops, initial, trigger, finishes, frontier, b)
    review = entry_review(graph, parent, trigger, live, protected, why, m['agency'], retained, b)
    out['admission'] = before
    out['frontier'] = frontier
    out['entry'] = review
    out['live'] = len(live) - 1
    out['protected'] = len(kept)
    out['supervisor'] = []
    out['unprotected'] = []
    affected = set()
    for s, edges in graph.items():
        if not s[0]:
            continue
        b.check(len(edges) + 1)
        if s not in kept:
            out['unprotected'].append(dict(state=sorted(s[1]), possible=s in live, **why[s]))
            continue
        rejected = sorted(set(edges) - set(kept[s]))
        require(all(m['agency'][a] != 'external' for a in rejected), '候选监控方案试图拒绝外部事件')
        affected.update(rejected)
        out['supervisor'].append(dict(state=sorted(s[1]), allow=sorted(kept[s]), would_veto=rejected,
                                      next_on_example=protected[s][0]))
    out['would_limit'] = sorted(affected | {r['event'] for r in before.get('would_veto', [])})
    require(all(m['agency'][a] != 'external' for a in out['would_limit']), '外部事件不能作为限制对象')
    out['routes'] = []
    eligible = set(ops) - {trigger}
    for state, steps in starts.items():
        info = dict(steps=steps, facts=sorted(state[1]))
        if state not in live:
            info.update(possible=False)
        else:
            info.update(possible=True, one_way=suffix(state, live),
                        cuts=cuts(graph, state, eligible, b, limit))
        out['routes'].append(info)
    out['complete'] = all(row.get('cuts', {}).get('complete', True) for row in out['routes'])
    if not out['complete']:
        out.update(status='partial', reason='已分析承诺与出路，最小阻断组未列完')
    else:
        out['status'] = 'obstacle' if len(live) - 1 < out['pending_states'] else 'possible'
    return out


def page(m, r):
    if 'frontier' not in r:
        return '# 未作出承诺判断\n\n' + r['reason'] + '\n'
    p = m['promise']
    say = {a: row['say'] for a, row in m['actions'].items()}

    def steps(seq):
        return ' → '.join(say[a] for a in seq)

    out = ['# 还能不能兑现', '', '原话写的是“' + p['quote'] + '”。']
    if p['basis'] == 'proposed':
        out += ['以下履约要求是试探性解释，仍需确认。']
    out += ['以下结论依赖假设的动作、先后条件和控制权。']
    if r['tentative_actions']:
        out += ['这些动作取自未定措辞，需单独确认。' + '、'.join(say[a] for a in r['tentative_actions']) + '。']
    if r['frontier']:
        f = r['frontier'][0]
        out.extend(['', '先走到这一步。' + steps(f['prefix']) + '。', '',
                    '原本可以' + steps(f['alternative']) + '。若这时' + say[f['event']] +
                    '，按已列的全部动作，再也走不到“' + p['say'] + '”。'])
        if f['actor'] == 'external':
            out.append('这一步由外部决定，不能擅自拦下。')
        if f['preparation']:
            d = f['preparation']
            note = ('在允许保留的操作中，还有一条路。' if d['under_supervisor'] else
                    '在原方案里改变顺序，有机会办到。外部仍可能插入，这条路不能作保。')
            out.extend(['', note,
                        steps(d['first'] + [d['then']] + d['finish']) + '。'])
            if d['outside']:
                out.append('其中“' + steps(d['outside']) + '”需要别人参与，不一定来得及。')
    elif not r['live']:
        out += ['', '每次承诺后都找不到兑现路线。先核实承诺是否成立、兑现动作是否写全。']
    elif r['entry']['unviable']:
        out += ['', '有些情况下，一接下这件事就已经没有兑现路线。']
    else:
        out += ['', '在已声明的范围内，每个未兑现状态都保留至少一条完成途径。']
    entry = r['entry']
    bad = [x for x in entry['entries'] if not x['preserve']]
    if bad:
        example = bad[0]
        out += ['', '## 受理之前先核实一件事', '']
        if r['admission']['status'] == 'external_path':
            out.append('只靠外部动作也能走到不能保住出路的承诺。仅靠本方拦截无法解决。')
        elif r['admission']['status'] == 'no_admission':
            out.append('限制之后连一笔都接不进来，需要另补履约能力。')
        elif entry['external_bad_entry']:
            out.append('承诺由外部发起，本方无法直接拦下。请检查受理前哪些操作会把人带到不安全的入口。')
        elif example['trial_before_trigger']:
            order = steps(example['trial_before_trigger'])
            out += ['**能否先完成“' + order + '”，然后才让“' + say[p['trigger']] + '”生效？**',
                    '', '这是调整受理条件的建议。提前这一步可能改变原先享有的权利。']
            if example['depends_on']:
                out.append('前置动作还需要外部配合。')
        else:
            out.append('目前这组条件下无法接下并始终保留出路。先核对是否还缺一条交付方式或外部约定。')
    out += ['', '保留一条路不保证一定能完成。拒绝所有申请不能算兑现。方案没有自动采纳。']
    if not r['complete']:
        out += ['', r['reason']]
    return '\n'.join(out) + '\n'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('model', type=Path)
    cli.add_argument('--out', required=True, type=Path)
    cli.add_argument('--states', default=4096, type=int)
    cli.add_argument('--limit', default=16, type=int)
    cli.add_argument('--ms', default=10000, type=int)
    cli.add_argument('--work', default=800000, type=int)
    a = cli.parse_args()
    try:
        m = read(a.model)
        b = Budget(a.work, a.ms)
        try:
            r = solve(m, b, a.states, a.limit)
        except (Limit, RecursionError) as ex:
            r = dict(status='unknown', reason=str(ex), adopted=False, frozen=False,
                     complete=False, input=digest(m))
        r['stats'] = b.stats()
        deps = ('obstacles', 'loss_rules', 'learn_rules', 'correction_sets', 'premises', 'finite_rules',
                'contrast', 'spec_only', 'reply_review', 'reconcile')
        r.update(format='obstacle-1', modules={n: sha(Path(__file__).with_name(n+'.py')) for n in deps})
        r['seal'] = digest(r)
        a.out.mkdir(exist_ok=False, parents=True)
        for name, obj in [('input', m), ('obstacles', r)]:
            (a.out / (name + '.json')).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n',
                                                 encoding='utf8')
        (a.out / 'scene.md').write_text(page(m, r), encoding='utf8')
        print(r['status'], r.get('pending_states', 0), 'pending,', len(r.get('frontier', ())), 'losses')
        return {'possible': 0, 'obstacle': 1, 'untriggered': 1, 'revise': 1,
                'partial': 3, 'unknown': 3}[r['status']]
    except (KeyError, AttributeError, TypeError, OSError, ValueError, IndexError) as e:
        print('材料或范围不完整', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
