"""Find minimal added observations, outside promises or abilities for a sure outcome.

Finite hidden states. A command is followed by one adversarial result, then
a public reply and visible post-state. No fairness or implicit idle step.
"""
import argparse
from collections import defaultdict, deque
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assurance_audit import audit
from contrast import read, sha
from control import minimax
from correction_sets import enumerate_corrections
from learn_rules import check_quote
from premises import Budget, Limit
from spec_only import compile_pred, digest, keys, label, require


def _names(table, *, empty=False):
    require(isinstance(table, dict) and (empty or table) and
            all(label(k) and k.isidentifier() for k in table), '需要带有标识符的对象')


def validate(m, b):
    keys(m, 'source fields visible start goal bad actions causes states', 'private')
    require(label(m['source']), '需要原话')
    for k in ['fields', 'actions', 'states', 'start', 'causes']:
        _names(m[k], empty=k == 'causes')
    require(m['start'].keys() <= m['states'].keys() and all(map(label, m['start'].values())),
            '需要写出有限初始情形及其经过')
    fields = m['fields']
    require(all(map(label, fields.values())), '每个事实都需要说明')
    for name in ['visible', 'private']:
        v = m.get(name, [])
        require(isinstance(v, list) and all(map(label, v)) and
                len(v) == len(set(v)) and set(v) <= fields.keys(), '可见与保密字段必须取自事实')
    hidden = fields.keys() - set(m['visible'])
    require(set(m.get('private', [])) <= hidden, '保密字段不能出现在观察中')
    preds = {}
    for key in ['goal', 'bad']:
        r = m[key]
        keys(r, 'quote test')
        require(label(r['quote']), '交付目标与不能做的事须有原句')
        check_quote(m['source'], r['quote'], b)
        fn = compile_pred(r['test'], {'$': {k: [False, True] for k in fields}}, '$')
        preds[key] = fn

    catalog = {'see:' + k: dict(kind='information', say=fields[k])
               for k in sorted(hidden - set(m.get('private', [])))}
    for kind in ('actions', 'causes'):
        for k, row in m[kind].items():
            b.check()
            keys(row, 'say quote' + (' kind' if kind == 'actions' else ''))
            require(label(row['say']) and label(row['quote']) and row['quote'] in m['source'],
                    '需要动作或外因的说明和连续原文。新增能力也要标明针对原话的哪一处')
            if kind == 'causes':
                catalog['exclude:' + k] = dict(kind='environment', say=row['say'], removes=[])
            else:
                require(row['kind'] in ('proposal', 'base'), '区分本来可做的动作和试提的新能力')
                if row['kind'] == 'base':
                    check_quote(m['source'], row['quote'], b)
                else:
                    catalog['enable:' + k] = dict(kind='capability', say=row['say'])

    goal, bad, used = set(), set(), set()
    for name, row in m['states'].items():
        b.check(1 + len(fields))
        keys(row, 'values moves')
        require(isinstance(row['values'], dict) and row['values'].keys() == fields.keys() and
                all(type(v) is bool for v in row['values'].values()), '逐状态填写每个布尔事实')
        require(isinstance(row['moves'], dict) and row['moves'].keys() == m['actions'].keys(),
                '逐状态逐动作列出全部可能结果。仅禁止执行时用 null')
        if preds['goal'](row['values']):
            goal.add(name)
        if preds['bad'](row['values']):
            bad.add(name)
        for act, outcomes in row['moves'].items():
            b.check()
            if outcomes is None:
                continue
            used.add(act)
            require(isinstance(outcomes, list) and outcomes, '不能用空结果代替无法办理')
            for i, branch in enumerate(outcomes):
                b.check()
                keys(branch, 'to reply', 'cause')
                require(branch['to'] in m['states'] and label(branch['reply']),
                        '无效的后继或回执。无回执也需要统一的可见标记')
                if 'cause' in branch:
                    k = branch['cause']
                    require(k in m['causes'], '被排除的外因须有说明和依据')
                    catalog['exclude:' + k]['removes'].append(
                        dict(state=name, action=act, branch=i, to=branch['to'], reply=branch['reply']))
    require(used == m['actions'].keys(), '有动作在每个状态都不可用，请核对能力与先决条件')
    require(all(row.get('removes', True) for row in catalog.values()), '有外因未对应任何结果')
    b.check()
    return dict(model=m, catalog=catalog, goal=goal, bad=bad)


def configure(c, gains, b):
    m = c['model']
    require(gains <= c['catalog'].keys(), '增补不在当前候选范围内')
    seen = sorted(set(m['visible']) | {k[4:] for k in gains if k.startswith('see:')})
    acts = sorted(k for k, v in m['actions'].items() if v['kind'] == 'base' or 'enable:' + k in gains)
    rows = {}
    for s, state in sorted(m['states'].items()):
        rows[s] = {}
        for a, moves in sorted(state['moves'].items()):
            b.check()
            if moves is not None:
                b.check(len(moves))
                kept = [v for v in moves if 'cause' not in v or 'exclude:' + v['cause'] not in gains]
                # Check even unreachable and optional rows. Emptiness must persist under every extension.
                if not kept:
                    return None, dict(state=s, action=a)
                if a in acts:
                    rows[s][a] = kept
    return (seen, rows), None


class _Steps:
    def __init__(self, budget):
        self.tick = budget.check


def graph(c, setup, b, cap, *, ideal=False):
    fields, rows = setup
    states = c['model']['states']
    beliefs, ids, choices, replies, targets = [], {}, [], [], []

    def put(members):
        key = tuple(sorted(members))
        if key not in ids:
            if len(ids) >= cap:
                raise Limit('观察后的可能状态组数达到上限')
            ids[key] = len(ids)
            beliefs.append(key)
        return ids[key]

    def observe(s):
        b.check(1 + len(fields))
        return (s,) if ideal else tuple(states[s]['values'][f] for f in fields)

    groups = defaultdict(set)
    for s in states if ideal else c['model']['start']:
        groups[observe(s)].add(s)
    initial = [put(group) for _, group in sorted(groups.items())]
    for i, group in enumerate(beliefs):
        b.check(len(group))
        actions = {}
        choices.append(actions)
        outcomes = {}
        replies.append(outcomes)
        if c['bad'].intersection(group):
            continue
        if c['goal'].issuperset(group):
            targets.append(i)
            continue
        common = set(rows[group[0]])
        for s in group[1:]:
            b.check(len(common) + 1)
            common.intersection_update(rows[s])
        for a in sorted(common):
            post = defaultdict(set)
            for s in group:
                for edge in rows[s][a]:
                    post[edge['reply'], observe(edge['to'])].add(edge['to'])
            answer = {k: put(v) for k, v in sorted(post.items())}
            outcomes[a] = answer
            actions[a] = {a: sorted(set(answer.values()))}
    arena = dict(sets=beliefs, initial=initial, targets=targets, choices=choices)
    score = minimax(arena, dict.fromkeys(c['model']['actions'], 1), _Steps(b))
    return arena, replies, score


def certificate(c, gains, b, cap):
    setup, invalid = configure(c, gains, b)
    if invalid is not None:
        return dict(gains=sorted(gains), status='invalid', emptied=invalid)
    arena, replies, score = graph(c, setup, b, cap)
    won = score['worst'] is not None
    nodes, ids, todo = [], {}, deque()

    def put(i):
        if i not in ids:
            ids[i] = len(ids)
            todo.append(i)
        return ids[i]

    def edge(k, target):
        b.check(1 + len(k[1]))
        return dict(reply=k[0], seen=dict(zip(setup[0], k[1])), to=put(target))

    roots = [put(i) for i in arena['initial']] if won else [
        put(next(i for i in arena['initial'] if score['rank'][i] is None))]
    while todo:
        i = todo.popleft()
        b.check(1 + len(arena['sets'][i]))
        node = dict(states=list(arena['sets'][i]))
        if won:
            cmd = score['policy'].get(i)
            results = [edge(k, j) for k, j in replies[i].get(cmd, {}).items()]
            node.update(rank=score['rank'][i][1], act=cmd, results=results)
        else:
            responses = {}
            for a, (_, target) in score['countermoves'][i].items():
                for k, j in replies[i][a].items():
                    b.check()
                    if j == target:
                        responses[a] = edge(k, j)
                        break
            node.update(responses=responses)
        nodes.append(node)
    return dict(gains=sorted(gains), status='win' if won else 'lose', roots=roots, nodes=nodes)


def diagnose(c, b, cap):
    """Contrast the real initial information with perfect state observation as a ceiling."""
    m = c['model']
    setup, _ = configure(c, frozenset(), b)
    arena, _, sol = graph(c, setup, b, cap, ideal=True)
    won = {state for (state,), rank in zip(arena['sets'], sol['rank']) if rank is not None}
    options = {}
    groups = defaultdict(list)
    for s in sorted(m['start']):
        facts = m['states'][s]['values']
        groups[tuple(facts[f] for f in setup[0])].append(s)
        if s in won:
            # Include actions even at successful states: stopping can be unsafe
            # from another hidden state in the group. null means stop.
            actions = [None] if s in c['goal'] else []
            for act, moves in setup[1][s].items():
                b.check(len(moves))
                if all(edge['to'] in won for edge in moves):
                    actions.append(act)
            options[s] = actions

    def shared(group):
        b.check(1 + len(group) * len(m['actions']))
        return not group or set.intersection(*(set(options[s]) for s in group))

    clashes = []
    for group in groups.values():
        current = [s for s in group if s in won]
        if shared(current):
            continue
        for s in list(current):
            trial = [x for x in current if x != s]
            if not shared(trial):
                current = trial
        clashes.append(current)
    return dict(insufficient_even_if_visible=sorted(m['start'].keys() - won),
                first_with_perfect_information=options, no_common_first_move=clashes)


def minimal_cover(catalog, positive, negative, b):
    """Look for *any* uncovered subset without resubmitting games to minimax.

    Known winning/invalid D covers its supersets. A losing L covers its
    subsets. Any missing set must avoid every D and hit every complement of L.
    """
    all_keys = frozenset(catalog)
    misses = [all_keys - s for s in negative]
    todo, visited = [frozenset()], set()
    while todo:
        candidate = todo.pop()
        b.check(1 + len(candidate))
        if candidate in visited:
            continue
        visited.add(candidate)
        for known in positive:
            b.check(1 + len(known))
            if known <= candidate:
                break
        else:
            outstanding = []
            for need in misses:
                b.check(len(need) + 1)
                if need.isdisjoint(candidate):
                    outstanding.append(need)
            if not outstanding:
                return sorted(candidate)
            for key in sorted(min(outstanding, key=len)):
                b.check(1 + len(candidate))
                todo.append(candidate | {key})
    return None


def check_family(c, out, b, *, checked=False):
    """Verify the set bounds and links to the certificates. No optimizer needed."""
    positive, negative = [], []
    universe = set(c['catalog'])
    require(out['input'] == digest(c['model']) and out['catalog'] == c['catalog'] and
            not out['adopted'] and not out['frozen'], '材料、搜索范围或采纳状态不一致')
    require(out['base'] == digest([]), '起点不能有附加条件')
    trials = out['trials']
    for k, r in trials.items():
        b.check()
        require(k == digest(r['gains']), '条件和证据引用不一致')
        if not checked:
            require(audit(c['model'], r, b), '证书不成立')
        if r['status'] == 'lose':
            negative.append(frozenset(r['gains']))
    for name, status in [('solutions', 'win'), ('discarded', 'invalid')]:
        for row in out[name]:
            b.check()
            trial = trials[row['trial']]
            current = frozenset(trial['gains'])
            require(trial['status'] == status and row['needs'] == trial['gains'] and
                    row['without'].keys() == current and current <= universe and current not in positive,
                    '增补证明、删空或极小项不一致')
            for k, ref in row['without'].items():
                b.check()
                other = trials[ref]
                require(other['status'] == 'lose' and set(other['gains']) == current - {k},
                        '去掉一项后仍未证明失败')
            positive.append(current)
    base = trials[out['base']]['status']
    require(base in ('lose', 'win') and (base == 'win') == (frozenset() in positive),
            '原始情形与最小增补矛盾')
    if out['complete']:
        require(out['status'] == ('sufficient' if base == 'win' else
                                  'alternatives' if out['solutions'] else 'insufficient'), '汇总结论矛盾')
        missing = minimal_cover(universe, positive, negative, b)
        require(missing is None, f'尚缺 {missing} 的证据')
    else:
        require(out['status'] == 'partial', '检查未完不能声称找到全部方案')
    return True


def solve(m, b, cap=4096, limit=32):
    require(type(cap) is int and cap > 0 and (limit is None or type(limit) is int and limit > 0),
            '状态组数与搜索条数须为正数')
    result = dict(input=digest(m), complete=False, status='unknown', adopted=False, frozen=False,
                  trials={}, solutions=[], discarded=[], base=digest([]), bound=cap, limit=limit)
    try:
        c = validate(m, b)
        result['catalog'] = c['catalog']
        costs = dict.fromkeys(c['catalog'], 1)

        def query(kept):
            gains = frozenset(costs.keys() - kept)
            key = digest(sorted(gains))
            if key not in result['trials']:
                answer = certificate(c, gains, b, cap)
                require(audit(m, answer, b), '独立复核未通过')
                result['trials'][key] = answer
            # Invalid is a pruning fact only. No such change may be offered as a solution.
            return result['trials'][key]['status'] in ('invalid', 'win'), key

        win, base = query(costs.keys())
        if win:
            result['solutions'].append(dict(needs=[], trial=base, without={}))
            result.update(complete=True, status='sufficient')
        else:
            result['status'] = 'partial'
            search = enumerate_corrections(costs, query, b, limit=limit)
            for row in search['repairs']:
                r = result['trials'][row['witness']]
                group = 'solutions' if r['status'] == 'win' else 'discarded'
                result[group].append(dict(needs=row['drop'], trial=row['witness'],
                                          without=row['restore_conflicts']))
            if search['complete']:
                result.update(complete=True, status='alternatives' if result['solutions'] else 'insufficient')
            else:
                result.update(reason=search['reason'])
        check_family(c, result, b, checked=True)
        result['checked'] = True
        if not win:
            try:
                result['information'] = diagnose(c, b, cap)
            except Limit as e:
                result['information_unknown'] = str(e)
    except (Limit, RecursionError) as e:
        result.update(complete=False, checked=False, reason=str(e) or '推演未完',
                      status='partial' if result['base'] in result['trials'] else 'unknown')
    return result


def page(m, r):
    title = '# 现在能否保证“' + m['goal']['quote'] + '”\n\n'
    if not r.get('checked'):
        return title + '没有完成复核，保留未决。' + r['reason'] + '\n'
    if r['status'] == 'sufficient':
        cert = r['trials'][r['base']]
        rank = max(cert['nodes'][i]['rank'] for i in cert['roots'])
        return title + f'按所列动作和外界反应，最多 {rank} 步能确认完成。仍需核实假设。\n'
    lines = ['按原有信息和能力，即使每次都选得最好，仍无法保证。以下推演以输入的状态和分支为限。']
    info = r.get('information', {})
    clashes = info.get('no_common_first_move', [])
    if clashes:
        lines += ['', '最初看起来一样的情形，已经要求不同的第一步。', '']
        for state in clashes[0]:
            opts = info['first_with_perfect_information'][state]
            actions = '或'.join('停止办理' if a is None else m['actions'][a]['say'] for a in opts)
            lines.append('- ' + m['start'][state] + '。即便往后能看清每个状态，现在也只能选' + actions + '。')
    impossible = info.get('insufficient_even_if_visible', [])
    if impossible:
        lines += ['', '即使每一步都知道实际情况，从“' + m['start'][impossible[0]] +
                  '”开始也不能保证完成。只补记录还不够。']
    if r['solutions']:
        lines += ['', '## 可以核实的条件', '']
        for i, row in enumerate(r['solutions'], 1):
            names = []
            for gain in row['needs']:
                v = r['catalog'][gain]
                prefix = dict(capability='能办理', environment='外界保证不会发生',
                              information='开始前和每一步后都能可靠查明是否')[v['kind']]
                names.append(prefix + '“' + v['say'] + '”')
            lines.append(f'{i}. ' + '，同时'.join(names) + '。')
        key = r['solutions'][0]['needs'][0]
        item = r['catalog'][key]
        ask = dict(capability='“{}”。这一点目前有保障吗？',
                   environment='有什么依据保证不会发生“{}”？',
                   information='在第一次操作之前和每次操作后，能可靠查清“{}”是否属实吗？')
        lines += ['', '先核实一件事。' + ask[item['kind']].format(item['say'])]
    elif r['complete']:
        lines += ['', '所列补充办法即使组合使用，也没有一组既保留实际反应又能保证结果。需要另找信息、能力或约定。']
    if r['discarded']:
        lines += ['', '有些限制会把一个动作的所有反应删光，这些都已排除。']
    if not r['complete']:
        lines += ['', '但还未列完。' + r['reason']]
    lines += ['', '每项按一个条件计，代价未评定。新增能力与外部约定都待核实，尚未采纳。']
    return title + '\n'.join(lines) + '\n'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('model', type=Path)
    cli.add_argument('--out', required=True, type=Path)
    cli.add_argument('--groups', default=4096, type=int)
    cli.add_argument('--limit', default=32, type=int)
    cli.add_argument('--ms', default=10000, type=int)
    cli.add_argument('--work', default=800000, type=int)
    args = cli.parse_args()
    try:
        m, b = read(args.model), Budget(args.work, args.ms)
        r = solve(m, b, args.groups, args.limit)
        deps = ('assurances', 'assurance_audit', 'control', 'correction_sets', 'learn_rules',
                'contrast', 'spec_only', 'reply_review', 'premises')
        r.update(format='assurance-1', stats=b.stats(),
                 modules={k: sha(Path(__file__).with_name(k + '.py')) for k in deps})
        r['seal'] = digest(r)
        args.out.mkdir(parents=True, exist_ok=False)
        for name, obj in [('input', m), ('assurances', r)]:
            (args.out / (name + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                     encoding='utf8')
        (args.out / 'scene.md').write_text(page(m, r), encoding='utf8')
        print(r['status'], len(r['trials']), 'trials,', len(r['solutions']), 'proposals', r['stats'])
        return dict(sufficient=0, alternatives=1, insufficient=1, partial=3, unknown=3)[r['status']]
    except (ValueError, TypeError, OSError, KeyError, AttributeError, IndexError) as e:
        print('输入或证据不完整', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
