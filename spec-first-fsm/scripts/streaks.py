"""Find single-rule disagreements about consecutive successes and reopening."""
import argparse
from collections import deque
from itertools import combinations, groupby, product
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from contrast import read, sha
from learn_rules import check_quote
from premises import Budget, Limit
from spec_only import digest, keys, label, require


INITIAL = (0, True)
FIELDS = {'scope': '范围', 'target': '对象', 'threshold': '达标条件',
          'pause': '暂停动作', 'reopen': '重新开放', 'segment': '普通分段'}


def parse(m, b):
    keys(m, 'source scope target threshold pause reopen', 'segment observations')
    source = m['source']
    require(label(source) and len(source) <= 8192, '需要不超过 8192 字的原话')
    events = ['hit', 'miss', 'reopen']
    if 'segment' in m:
        events.append('segment')

    def cite(row):
        q = row['anchor']
        b.check(1 + len(source)//512)
        require(row['basis'] in ('given', 'assumed') and label(q) and q in source,
                '给定或假设都须标明连续原话线索')
        if row['basis'] == 'given':
            check_quote(source, q, b)

    for k in FIELDS:
        if k not in m:
            continue
        row = m[k]
        extra = 'unit' if k == 'scope' else 'name count' if k == 'threshold' else 'name'
        keys(row, 'basis anchor ' + extra)
        cite(row)
        if k == 'scope':
            require(row['unit'] == 'single', '仅支持同一人和同一对象')
        else:
            name = row['name']
            require(label(name) and len(name) <= 80 and name.isprintable() and not set('？?') & set(name),
                    '请用单行名称，不要填问题')
            require(row['basis'] == 'assumed' or name in row['anchor'], '给定名称须取自引文')
    n = m['threshold']['count']
    require(type(n) is int and 1 <= n <= 128, '次数应为 1 至 128 的整数')
    rows = m.get('observations', [])
    require(isinstance(rows, list) and len(rows) <= 128, '至多 128 条观察')
    ids = set()
    for row in rows:
        keys(row, 'id basis anchor trace shown', 'available')
        cite(row)
        require(label(row['id']) and row['id'] not in ids, '观察需要不同编号')
        ids.add(row['id'])
        t = row['trace']
        require(isinstance(t, list) and 1 <= len(t) <= 1024 and all(e in events for e in t),
                '从起点列出 1 至 1024 步，普通分段须已声明')
        require(type(row['shown']) is bool and
                (type(row.get('available')) is bool if row['shown'] else 'available' not in row),
                '只在展示末步结果时填写能否继续')
    return n, events, rows


def advance(n, rule, state, event):
    """Hidden saturated counter and observable availability. None means the action cannot occur."""
    count, available = state
    if not available:
        if event != 'reopen':
            return None
        if rule['reopen'] == 'recheck':  # Negative control only.
            return count, count < n
        return (0 if rule['reopen'] == 'clear' else count), True
    if event == 'hit':
        count = min(n, count + 1)
        return count, count < n
    if event == 'miss':
        return INITIAL
    if event == 'segment':
        return INITIAL if rule['segment'] == 'clear' else state
    return None


def replay(n, rule, trace, b):
    state, steps = INITIAL, []
    for event in trace:
        b.check()
        state = advance(n, rule, state, event)
        if state is None:
            break
        steps.append(dict(event=event, counter=state[0], available=state[1]))
    return steps


def observations(n, rules, rows, b):
    """Each trace starts afresh. A hidden final result still requires every action to occur."""
    given = set(range(len(rules)))
    viable, checks = given.copy(), []
    for row in rows:
        rejected = {}
        for i, rule in enumerate(rules):
            steps = replay(n, rule, row['trace'], b)
            if len(steps) != len(row['trace']):
                rejected[i] = dict(blocked_step=len(steps) + 1)
            elif row['shown'] and steps[-1]['available'] != row['available']:
                rejected[i] = dict(actual=steps[-1]['available'])
        if row['basis'] == 'given':
            given.difference_update(rejected)
        viable.difference_update(rejected)
        checks.append(dict(id=row['id'], basis=row['basis'], rejected=[
            dict(rule=i, **reason) for i, reason in rejected.items()]))
    return sorted(given), sorted(viable), checks


def shortest(n, events, left, right, b):
    """Breadth first over pairs with identical visible histories up to the next action."""
    start = (INITIAL, INITIAL)
    queue, prev = deque([start]), {start: None}
    while queue:
        state = queue.popleft()
        for event in events:
            b.check()
            a = advance(n, left, state[0], event)
            c = advance(n, right, state[1], event)
            require((a is None) == (c is None), '动作可行性必须由当前能否继续决定')
            if a is None:
                continue
            if a[1] != c[1]:
                path = [event]
                while state != start:
                    b.check()
                    state, via = prev[state]
                    path.append(via)
                return path[::-1]
            pair = a, c
            if pair not in prev:
                prev[pair] = state, event
                queue.append(pair)
    return None


def witness(n, rules, i, j, trace, b):
    runs = [replay(n, rules[k], trace, b) for k in (i, j)]
    require(all(len(x) == len(trace) for x in runs)
            and [k for k, (a, c) in enumerate(zip(*runs)) if a['available'] != c['available']] == [len(trace)-1],
            '两边应在同一经历末步首次出现可见分歧')
    return dict(pair=[i, j], trace=trace, runs=runs)


def solve(m, b):
    n, events, rows = parse(m, b)
    axes = ['reopen'] + (['segment'] if 'segment' in events else [])
    rules = [dict(zip(axes, values)) for values in product(('clear', 'keep'), repeat=len(axes))]
    given, live, checks = observations(n, rules, rows, b)
    r = dict(input=digest(m), conditional=True, adopted=False, frozen=False,
             initial=dict(counter=0, available=True), observable=['available'],
             assumptions=[k for k in FIELDS if k in m and m[k]['basis'] == 'assumed'],
             rules=rules, given_only=given, surviving=live, checks=checks, scenes={})
    if not live:
        return dict(r, status='conflict', needs_assumption=bool(given))

    # Deliberately break the promise of a usable reopening. This is never a surviving rule.
    invalid = dict(rules[0], reopen='recheck')
    probe = ['hit'] * n + ['reopen']
    bad = replay(n, invalid, probe, b)
    require(not bad[-1]['available'] and advance(n, invalid, (n, False), 'hit') is None,
            '反例应在重新开放后仍不能行动')
    r['excluded'] = dict(rule=invalid, run=bad, reason='reopen_unusable')

    best, joint = {}, None
    for i, j in combinations(live, 2):
        changed = [a for a in axes if rules[i][a] != rules[j][a]]
        trace = shortest(n, events, rules[i], rules[j], b)
        if not trace:
            continue
        if len(changed) > 1:
            if joint is None:
                joint = i, j, trace
            continue
        axis = changed[0]
        if axis not in best or len(trace) < len(best[axis][2]):
            best[axis] = i, j, trace
    for axis in axes:
        if axis in best:
            r['scenes'][axis] = witness(n, rules, *best[axis], b)
    if best:
        # Prefer the explicitly promised return over a potentially hypothetical interruption.
        return dict(r, status='conditional', focus=next(iter(r['scenes'])))
    if joint is not None:
        return dict(r, status='coupled', joint=witness(n, rules, *joint, b))
    return dict(r, status='same')


def story(m, trace):
    parts = []
    last = None
    for e, run in groupby(trace):
        count = len(list(run))
        if e == 'hit':
            action = m['threshold']['name']
            if last == 'reopen' and count == 1:
                parts.append('第一次就' + action)
            else:
                parts.append(('连续' if count > 1 else '') + f'{action}{count}次')
        elif e == 'miss':
            parts.extend(['一次没有' + m['threshold']['name']] * count)
        else:
            if e == 'reopen':
                parts.append(m['pause']['name'])
            parts.extend([m[e]['name']] * count)
        last = e
    return '，'.join(parts)


def page(m, r):
    if r['status'] == 'unknown':
        return '仍未确定。' + r['reason'] + '\n'
    n = m['threshold']['count']
    who = '只看同一人，前后都是同' + m['target']['name']
    lines = ['# 连续达标与重新开放（内部试算）', '', who + '。起初可继续，连续次数为零。',
             f"每次{m['threshold']['name']}后检查是否至少 {n} 次，未成功则清零。只比较同一对象能否继续。",
             '没有核对多轮决定。给定内容仍须复核引文、适用范围和例外，推演不采纳规则。']
    if r['assumptions']:
        assumptions = ['按个人分别计算' if k == 'scope' else FIELDS[k] + '为「' + m[k]['name'] + '」'
                       for k in r['assumptions']]
        lines.append('助手暂设' + '、'.join(assumptions) + '。')
    if any(x['basis'] == 'assumed' for x in r['checks']):
        lines.append('筛选中含助手假设的观察，请与仅用给定观察的结果分开核对。')
    if r['status'] == 'conflict':
        lines.append('加上假设观察后才无解。' if r['needs_assumption'] else '仅用给定观察就没有相符的规则。')
        lines.append('先核对起点、动作能否发生、观察和规则范围。')
        return '\n'.join(lines) + '\n'
    lines += ['', '若旧记录一恢复就重判，尚未行动又会暂停，无法兑现重新开放。已排除该做法。']
    if r['status'] == 'same':
        lines.append('在这些条件下找不到可见分歧。')
    if r['status'] == 'coupled':
        lines.append('余下两种做法同时改了两项，无法单独归因，先核对观察。')
    for axis, scene in r['scenes'].items():
        title = '重新开放' if axis == 'reopen' else '普通分段'
        lines += ['', '## ' + title, '', story(m, scene['trace']) + '。']
        for i, steps in zip(scene['pair'], scene['runs']):
            choice = '清零' if r['rules'][i][axis] == 'clear' else '沿用旧次数'
            outcome = '还可以继续' if steps[-1]['available'] else '要' + m['pause']['name']
            lines.append(f'- {title}时{choice}，末步之后{outcome}。')
    if 'focus' in r:
        scenario = story(m, r['scenes'][r['focus']]['trace'])
        again = '又' if r['focus'] == 'reopen' else ''
        lines += ['', '## 只推荐核对这一点', '', who + '。假如' + scenario +
                  '，这时' + again + '要' + m['pause']['name'] + '，还是可以继续？']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--work', type=int, default=150000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        require(args.work > 0 and 0 < args.ms <= 600000, '工作量须为正，时限 1 至 600000 毫秒')
        require(args.input.stat().st_size <= 2**20, '输入限 1 MiB')
        m = read(args.input)
        b = Budget(args.work, args.ms)
        try:
            r = solve(m, b)
        except Limit as ex:
            r = dict(input=digest(m), status='unknown', reason=str(ex), adopted=False, frozen=False)
        r.update(format='streaks-1', stats=b.stats(), modules={k: sha(HERE/(k+'.py')) for k in
                 'streaks premises learn_rules finite_rules reply_review spec_only contrast'.split()})
        r['seal'] = digest(r)
        human = page(m, r)
        args.out.mkdir(exist_ok=False, parents=True)
        for name, data in [('input', m), ('streaks', r)]:
            (args.out/(name+'.json')).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
        (args.out/'scene.md').write_text(human, encoding='utf8')
        print(r['status'], r.get('focus', '-'))
        if r['status'] == 'unknown':
            return 3
        return int(r['status'] in ('conflict', 'coupled'))
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, OSError, RecursionError) as ex:
        print('需要修订', ex, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
