"""Carry one candidate with its exact domain, including exclusions. Never approve it."""
import argparse
from collections import deque
from itertools import product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import attribute_explore
from contrast import read
from finite_rules import predicate
from learn_rules import modules, target_of
from premises import Budget, Limit
from spec_only import compile_pred, digest, keys, label, require


def _trace_domain(m, target, expression, b):
    """Reconstruct the actually accessible rows by independent forward execution."""
    states, queue, rows = set(), deque(), {}

    def visit(state):
        if state not in states:
            if len(states) >= 4096:
                raise Limit('超出允许的可达状态上限，保留为未定')
            queue.append(state)
            states.add(state)

    def enabled(state, name):
        act = m['actions'][name]
        return all((lit.removeprefix('!') in state) == (not lit.startswith('!'))
                   for lit in act.get('requires', []))

    def run(state, name):
        act = m['actions'][name]
        return (state | frozenset(act['set'])) - set(act['clear'])

    start = frozenset(m['initial'])
    visit(start)
    while queue:
        state = queue.popleft()
        values = {f: f in state for f in m['facts']}
        b.check(1 + len(values) + len(m['actions']))
        for a in m['actions']:
            if not enabled(state, a):
                continue
            if a == target:
                rows[state] = expression(values)
                if not rows[state]:
                    continue
            visit(run(state, a))

    for ex in m['examples']:
        if ex['status'] == 'given':
            state = start
            for j, a in enumerate(ex['trace']):
                b.check(1 + len(state))
                result = enabled(state, a) and (a != target or rows[state])
                require(result == (j + 1 < len(ex['trace']) or ex['allow']),
                        '候选不能重放明确给出的历史')
                if result:
                    state = run(state, a)

    return rows, dict(kind='reachable', target=target, hard=m['actions'][target].get('requires', []),
                      hard_blocked=[sorted(s) for s in sorted(states - rows.keys(), key=sorted)])


def _attribute_domain(m, expression, b):
    fields = sorted(m['attributes'])
    rows, exclusions = {}, []

    def inside(s, condition):
        return all((k in s) == v for k, v in condition.items())

    for bits in product((False, True), repeat=len(fields)):
        b.check(1 + len(fields) + len(m['rules']))
        values = dict(zip(fields, bits))
        state = frozenset(k for k in fields if values[k])
        rules = [r for r in m['rules'] if inside(state, r['when'])]
        bans = sorted(r['id'] for r in rules if r['then'] is None)
        if bans:
            exclusions.append(dict(before=sorted(state), by=bans,
                                   masked=sorted(r['id'] for r in rules if r['then'] is not None)))
            continue
        ok = expression(values)
        require(all(r['then'] == ok for r in rules), '候选违反了适用范围内的明确要求')
        rows[state] = ok
    for record in m['records']:
        b.check(1 + len(rows))
        require(any(inside(state, record['known']) and result == record['outcome']
                    for state, result in rows.items()), '候选无法解释观察记录')
    return rows, dict(kind='attributes', excluded=exclusions)


def _checked_candidate(m, rule, syntax, b):
    """No assertion of uniqueness, completeness or optimality of this candidate."""
    keys(syntax, 'width branches')
    require(all(type(v) is int and v > 0 for v in syntax.values()) and syntax['branches'] <= 12,
            '候选的学习边界无效')
    attr = 'attributes' in m
    if attr:
        attribute_explore.validate(m, b)
        fields = m['attributes']
        target, allowed = None, fields
    else:
        target = target_of(m, b)
        fields = m['facts']
        allowed = m['actions'][target].get('test', fields)
    require(isinstance(rule, (list, tuple)) and len(rule) <= syntax['branches'] and len(allowed) <= 64,
            '候选分支或字段数超出声明')
    parts = []
    for part in rule:
        b.check()
        require(isinstance(part, (tuple, list)) and len(part) <= syntax['width'] and
                all(label(v) and v.removeprefix('!') in allowed for v in part) and
                len({v.removeprefix('!') for v in part}) == len(part), '候选条件超范围或重复')
        parts.append(list(part))
    expr = compile_pred(predicate(parts), {'$': {k: [False, True] for k in fields}}, '$')
    rows, scope = (_attribute_domain(m, expr, b) if attr
                   else _trace_domain(m, target, expr, b))
    require(rows, '没有可比较的情境')
    return rows, scope, parts


def capture(m, r, world, b):
    """Project the live part of one conditional report. Require the exact original input."""
    require(r.get('format') not in ('balance-1','permission-text-1'),
            '差额规则和中文许可访谈只用于比较，不能直接导出已确认条件')
    require(r['input'] == digest(m) and r['status'] == 'conditional' and
            r['adopted'] is False and r['frozen'] is False, '需要由当前材料得到的候选学习结果')
    b.check(len(r['worlds']) + 1)
    found = [w for w in r['worlds'] if w['id'] == world]
    require(len(found) == 1, '请指定当前候选表内唯一的行为编号')
    item = found[0]
    rows, scope, rule = _checked_candidate(m, item['rule'], r['syntax'], b)
    order = r['contexts']
    require(len(item['decisions']) == len(order) and
            all(v is None or type(v) is bool for v in item['decisions']), '行为表与情境编号不匹配')
    b.check(1 + len(order))
    fields = sorted(m['attributes'] if 'attributes' in m else m['facts'])
    require(all(k == sorted(set(k)) and set(k) <= set(fields) for k in order) and
            len({tuple(k) for k in order}) == len(order), '不可拼接或重复情境')
    table = {frozenset(k): ok for k, ok in zip(order, item['decisions']) if ok is not None}
    require(table == rows, '原始材料重放与候选表不同')
    if 'attributes' in m:
        require(len(rows) == len(order), '属性域不能把适用情境漏成未知')
        identifier = digest([m['attributes'], order, item['decisions']])[:16]
    else:
        require(r['target'] == scope['target'], '待学习动作变化')
        identifier = digest([r['target'], item['decisions'], order])[:16]
    require(identifier == world, '行为与学习结果编号不符')
    out = dict(format='conditional-rule-1', input=digest(m), origin=world,
               syntax=r['syntax'], rule=rule, fields=fields, scope=scope,
               allow=[sorted(s) for s in sorted(rows, key=sorted) if rows[s]],
               deny=[sorted(s) for s in sorted(rows, key=sorted) if not rows[s]],
               outside='outside', adopted=False, frozen=False)
    out['seal'] = digest(out)
    return out


def bind(m, artifact, b):
    """Return a lookup for *complete* facts. No default-false conversion outside the domain."""
    keys(artifact, 'format input origin syntax rule fields scope allow deny outside adopted frozen seal')
    require(artifact['seal'] == digest({k: v for k, v in artifact.items() if k != 'seal'}) and
            artifact['input'] == digest(m) and artifact['format'] == 'conditional-rule-1' and
            artifact['outside'] == 'outside' and artifact['adopted'] is False and
            artifact['frozen'] is False, '候选、来源或状态已变')
    rows, scope, _ = _checked_candidate(m, artifact['rule'], artifact['syntax'], b)
    fields = frozenset(m['attributes'] if 'attributes' in m else m['facts'])
    require(digest(scope) == digest(artifact['scope']) and artifact['fields'] == sorted(fields),
            '候选的适用范围或排除条件有误')
    for name, flag in [('allow', True), ('deny', False)]:
        require(artifact[name] == [sorted(s) for s in sorted(rows, key=sorted) if rows[s] == flag],
                '学习结果越出范围，或加入了不同结论')
    blocked = {frozenset(k) for k in scope.get('hard_blocked', ())}
    excluded = {frozenset(x['before']): tuple(x['by']) for x in scope.get('excluded', ())}

    def lookup(values):
        require(isinstance(values, dict) and values.keys() == fields and
                all(type(v) is bool for v in values.values()), '查询需要全部事实。未知不能默认填假')
        s = frozenset(k for k, v in values.items() if v)
        if s in rows:
            return dict(status='allow' if rows[s] else 'deny')
        if s in excluded:
            return dict(status='outside', reason='excluded', by=list(excluded[s]))
        if s in blocked:
            return dict(status='outside', reason='hard_guard')
        return dict(status='outside', reason='unreachable')

    return lookup


def load_report(folder):
    if (folder / 'permission.json').exists():
        from permission_session import verify
        require(not any((folder / f).exists() for f in (
            'input.json','rules.json','attributes.json','memory.json','balance.json')),
            '不同来源的候选报告请分目录存放')
        m={'source':(folder / 'source.txt').read_bytes().decode('utf-8-sig')}
        r=read(folder / 'permission.json')
        verify(m,r)
        return m,r
    model = read(folder / 'input.json')
    attrs = 'attributes' in model
    if (folder / 'balance.json').exists():
        from balance_rules import verify
        require(not attrs and not any((folder / f).exists() for f in ('rules.json','attributes.json','memory.json')),
                '不同来源的候选报告请分目录存放')
        r=read(folder / 'balance.json')
        verify(model,r)
        return model,r
    if (folder / 'memory.json').exists():
        from memory_questions import verify_source
        require(not attrs and not any((folder / name).exists() for name in ('rules.json', 'attributes.json')),
                '不同来源的候选报告请放在各自的目录中')
        r = read(folder / 'memory.json')
        verify_source(model, r)
        return model, r
    r = read(folder / ('attributes.json' if attrs else 'rules.json'))
    version = 'attribute-explore-2' if attrs else 'learn-rules-2'
    expected = modules('attribute_explore') if attrs else modules()
    require(r['format'] == version and r['seal'] == digest({k: v for k, v in r.items() if k != 'seal'})
            and r['modules'] == expected and r['input'] == digest(model),
            '候选记录、输入或推演程序有变化，请按当前版本复核')
    return model, r


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder', type=Path)
    cli.add_argument('world')
    cli.add_argument('--out', type=Path, required=True)
    cli.add_argument('--work', type=int, default=600000)
    cli.add_argument('--ms', type=int, default=6000)
    a = cli.parse_args()
    try:
        m, r = load_report(a.folder)
        artifact = capture(m, r, a.world, Budget(a.work, a.ms))
        with a.out.open('x', encoding='utf8') as f:
            json.dump(artifact, f, ensure_ascii=False, indent=2)
            f.write('\n')
        print('conditional', len(artifact['allow']), 'allow,', len(artifact['deny']), 'deny')
        return 0
    except (Limit, RecursionError) as e:
        print('未决', e, file=sys.stderr)
        return 3
    except (ValueError, TypeError, OSError, KeyError, AttributeError, IndexError) as e:
        print('材料或证据不完整', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
