"""Infer a single irreversible effect from a partial order of one-time milestones."""
import argparse
from collections import deque
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from contrast import read, sha
from learn_rules import check_quote
from premises import Budget, Limit
from reply_review import _explicit_hold
from review_scope import check
from spec_only import digest, keys, label, require
from upsets import Family


def members(x):
    while x:
        low = x & -x
        yield low.bit_length() - 1
        x ^= low


def _steps(items, all_steps):
    require(isinstance(items,list) and all(map(label, items)) and len(set(items)) == len(items)
            and set(items) <= all_steps.keys(), '步骤重复或不在本轮之中')
    return frozenset(items)


def _plain(x):
    return label(x) and x.isprintable() and not any(c in x for c in '？?')


def parse(m, b):
    keys(m, 'source steps result evidence', 'record')
    s, steps, result, evidence = m['source'], m['steps'], m['result'], m['evidence']
    require(label(s) and isinstance(steps,dict) and all(label(x) and x.isidentifier() for x in steps)
            and 1 <= len(steps) <= 64, '需要原话与 1 至 64 个步骤')
    require(isinstance(evidence,list), '请逐条列举已知情况')
    keys(result, 'ask anchor')
    require(label(result['ask']) and result['ask'].isprintable() and _plain(result['ask'].rstrip('。？?')),
            '用一个问题描述是否已经生效')
    refs, seen, deps = [result['anchor']], set(), {}
    for k, row in sorted(steps.items()):
        b.check()
        keys(row, 'name anchor after')
        require(_plain(row['name']) and row['name'] not in seen, '每步需要能区分的名称')
        seen.add(row['name'])
        deps[k] = _steps(row['after'], steps)
        refs.append(row['anchor'])
    seen.clear()
    for row in evidence:
        b.check()
        keys(row, 'id anchor done basis mode', 'value absent')
        key, mode = row['id'], row['mode']
        require(label(key) and key not in seen, '例子需要不同编号')
        seen.add(key)
        require(mode in ('exact','some','all') and (('absent' not in row) if mode == 'exact' else ('absent' in row)),
                '精确场景只填 done，不完整场景还要填 absent 并说明至少一次或每一次')
        done, absent = _steps(row['done'],steps), _steps(row.get('absent',[]),steps)
        require(not done & absent, '同一步不能既完成又未完成')
        require(row['basis'] in ('given', 'assumed', 'defer') and label(row['anchor'])
                and row['anchor'] in s, '需要有原话线索的给定、假设或暂缓')
        if row['basis'] == 'defer':
            require('value' not in row and mode == 'exact', '暂缓的是一个明确场景，不应填写答案')
        else:
            require(type(row.get('value')) is bool, '请区分已经生效和仍未生效')
        refs.append(row['anchor'])
    return refs, deps


def _provenance(m, review, b):
    if review:
        data = review['data']
        texts = {'opening':data['opening'],**{x['id']:x['reply'] for x in data['turns']}}
        table = {x['id']:x for x in review['claims']}
    for row in m['evidence']:
        b.check()
        if row['basis']=='assumed':
            continue
        q, text = row['anchor'], m['source']
        if review:
            cid = m['record']['anchors'][q]
            expected = 'defer' if row['basis']=='defer' else 'stated'
            require(table[cid]['kind']==expected and cid not in review['pending']['tentative'],
                    '给定结果须来自明确陈述，暂缓须来自相应答复')
            turns = {o['turn'] for o in review['origins'][cid] if q in o['quote']}
            require(len(turns)==1, '引文对应多轮，请扩充引文并重新核对')
            text = texts[turns.pop()]
        if row['basis']=='defer':
            require(_explicit_hold({'source':dict(original=text)},[dict(turn='source',quote=q)]),
                    '暂缓须有原话依据')
        else:
            check_quote(text,q,b)


def stages(deps, b, limit):
    """Order ideals in breadth order, with one witness linearization per ideal."""
    todo = deque([frozenset()])
    path = {frozenset(): []}
    next_steps = {}
    while todo:
        done = todo.popleft()
        b.check(1 + len(deps))
        choices = next_steps[done] = []
        for k, sources in deps.items():
            if k in done or not sources <= done:
                continue
            choices.append(k)
            nxt = done | {k}
            if nxt not in path:
                if len(path) >= limit:
                    raise Limit('可达阶段过多，请按同一轮履约缩小步骤范围')
                path[nxt] = path[done] + [k]
                todo.append(nxt)
    require(frozenset(deps) in path, '步骤前提存在循环，不能全部完成')
    return list(path), path, next_steps


def intervals(m, states, b):
    """Reduce quantified incomplete examples to the exact applicable endpoint."""
    constraints, held, impossible = [], [], []
    for row in m['evidence']:
        b.check(1 + len(states))
        lower = set(row['done'])
        upper = lower if row['mode'] == 'exact' else m['steps'].keys() - set(row['absent'])
        choices = [i for i,s in enumerate(states) if lower <= s <= upper]
        if not choices:
            impossible.append(row['id'])
            continue
        if row['basis'] == 'defer':
            held.append(dict(id=row['id'], stage=choices[0]))
            continue
        # Min and max exist by intersection and union of order ideals.
        positive = row['value']
        top = (row['mode'] == 'some') == positive
        selected = choices[-1] if top else choices[0]
        require(all((states[i] <= states[selected] if top else states[selected] <= states[i]) for i in choices),
                '未能确定不完整观察的边界')
        constraints.append(dict(id=row['id'], basis=row['basis'], mode=row['mode'], value=positive,
                                low=choices[0], high=choices[-1], possible=len(choices), stage=selected))
    return constraints, held, impossible


def closure(states, b):
    n = len(states)
    up = []
    for start in states:
        b.check(n)
        up.append(sum(1 << i for i,x in enumerate(states) if start <= x))
    return Family(up,b)


def _masks(constraints, family, b):
    yes, no = 0, 0
    for row in constraints:
        b.check()
        i = row['stage']
        if row['value']:
            yes |= family.up[i]
        else:
            no |= family.down[i]
    return yes, no


def _conflict(rows, family, b):
    # List a minimal pair. Do not claim to enumerate all conflicts.
    for pos in rows:
        if pos['value']:
            for neg in rows:
                b.check()
                if not neg['value'] and family.up[pos['stage']] & (1 << neg['stage']):
                    return dict(earlier=pos['id'],later=neg['id'],stages=[pos['stage'],neg['stage']])
    raise ValueError('未能重现冲突')


def model(family, true_mask, rows, b):
    """Replay every implication and observation, then retain the minimal true stages."""
    frontier = []
    for i in members(true_mask):
        b.check()
        require(not family.up[i] & ~true_mask, '生效后又失效')
        if family.down[i] & true_mask == 1 << i:
            frontier.append(i)
    triggers = 0
    for i in frontier:
        triggers |= family.up[i]
    require(triggers == true_mask, '最小生效条件无法重现政策')
    for row in rows:
        b.check()
        require(bool(triggers & (1 << row['stage'])) == row['value'], '与来源场景不一致')
    return dict(minimum=frontier, values=list(members(true_mask)))


def solve(m, b, *, limit=256, review=None):
    require(type(limit) is int and 1 <= limit <= 1024, '阶段数预算限 1 至 1024')
    anchors, deps = parse(m,b)
    independent = {x['anchor'] for x in m['evidence'] if x['basis']=='defer'}
    independent -= {x['anchor'] for x in m['evidence'] if x['basis']!='defer'}
    independent -= {x['anchor'] for x in [m['result'], *m['steps'].values()]}
    gate = check(m, review, anchors, protected=independent)
    result = dict(input=digest(m), status='conditional', review=gate, stage_limit=limit, adopted=False, frozen=False,
                  restrictions=['one_round','monotone','order_insensitive','one_occurrence','no_other_guards'])
    if not gate['probe']:
        return dict(result, status='withheld')
    _provenance(m, review, b)
    states, path, choices = stages(deps,b,limit)
    rows, held, impossible = intervals(m,states,b)
    out = result['stages'] = [dict(done=path[s], next=choices[s]) for s in states]
    result.update(constraints=rows, held=held, impossible=impossible)
    if impossible:
        return dict(result,status='unreachable')
    family = closure(states,b)
    given = [r for r in rows if r['basis']=='given']
    gy, gn = _masks(given,family,b)
    yes, no = _masks(rows,family,b)
    if yes & no:
        genuine = bool(gy & gn)
        return dict(result, status='conflict', needs_assumption=not genuine,
                    conflict=_conflict(given if genuine else rows,family,b))
    free = family.all & ~(yes | no)
    protected, held_fixed = 0, []
    for row in held:
        bit = 1 << row['stage']
        if bit & free:
            protected |= family.up[row['stage']] | family.down[row['stage']]
        else:
            held_fixed.append(dict(id=row['id'], by_given=bool(bit & (gy|gn))))
    if held_fixed:
        return dict(result,status='review',held_forced=held_fixed)
    for i, stage in enumerate(out):
        bit = 1 << i
        stage.update(value=True if bit & yes else False if bit & no else None,
                     by_given=bool(bit & (gy|gn)), protected=bool(bit & protected & free))
    result.update(held_forced=held_fixed, open_count=free.bit_count(), blocked_count=(protected & free).bit_count())
    if not free:
        return dict(result, status='same', policy_count=1, unique=model(family,yes,rows,b))
    eligible = free & ~protected
    # Counts are ancillary. A verified one-cell distinction stays useful on timeout.
    focus, exact = next(members(eligible),None), False
    if eligible:
        result['example'] = _neighbors(family, yes, rows, focus, b)
    try:
        count = family.count(free)
        result['policy_count'] = count
        require(count >= 2, '尚有未定阶段但缺少两种规则')
        if eligible:
            best = family.best(free, members(eligible))
            positive, negative = family.split(free,best)
            require(positive + negative == count and min(positive,negative)>0,'两种选择应穷尽当前解释')
            if best != focus:
                result['example'] = _neighbors(family, yes, rows, best, b)
            focus, exact = best, True
            result['split'] = dict(yes=positive, no=negative)
    except Limit as exc:
        result['ranking_unknown'] = str(exc)
    if focus is None:
        return dict(result,status='held')
    return dict(result, focus=focus, optimal_one_step=exact)


def _neighbors(family, yes, rows, i, b):
    """Smallest common true set above a free point. The two policies disagree there only."""
    on = yes | family.up[i]
    off = on & ~(1 << i)
    pair = [model(family, mask, rows, b) for mask in (on, off)]
    require(set(pair[0]['values']) ^ set(pair[1]['values']) == {i}, '分歧不止当前阶段')
    return dict(yes=pair[0], no=pair[1])


def page(m, r):
    if r['status'] == 'unknown':
        return '尚未得到可核对的生效条件。' + r['reason'] + '\n'
    notices = [r['review']['reason'], *r['review']['warnings']]
    if r['status'] == 'withheld':
        return '\n'.join(notices) + '\n'
    intro = ['# 到哪一步算数', '',
             '假设每步在本轮最多发生一次，做完同样的事就有同样的结果，生效后一直有效。没有另列的先后限制。']
    if any(x['basis']=='assumed' for x in m['evidence']):
        intro.append('这里有额外假设。请先复核，不能当作用户的决定。')
    if r['status'] == 'unreachable':
        intro.append('按列出的先后关系走不到这些例子。请先核对已经完成、尚未完成和没提到的步骤。')
        intro.extend(r['impossible'])
    elif r['status'] == 'conflict':
        c = r['conflict']
        intro.append(f"取两例各自的边界，例「{c['earlier']}」中完成的步骤在例「{c['later']}」中也都做了，"
                     '前例生效、后例未生效。两者合起来不符合不可逆假设。先核实轮次、撤销及顺序的影响。')
    elif r['status'] == 'review':
        intro.append('有暂缓场景已被其他前提推定。请核实前提和暂缓范围，保留未决，本轮不出规则和新问题。')
    else:
        if 'policy_count' in r:
            intro.append(f"共 {len(r['stages'])} 个可达阶段，符合条件的生效规则有 {r['policy_count']} 种。")
        if r['status'] == 'held':
            intro.append('剩余场景都会直接或间接决定暂缓的事，本轮停问。')
        elif r['status'] == 'same':
            starts = r['unique']['minimum']
            intro += ['', '以下任意一组都做完就生效。' if starts else '按这些前提，在本轮没有生效的机会。']
            for idx in starts:
                intro.append('- ' + ('、'.join(m['steps'][k]['name'] for k in r['stages'][idx]['done']) or '从一开始就生效'))
        else:
            row = r['stages'][r['focus']]
            done = '，'.join(m['steps'][k]['name'] for k in row['done'])
            waiting = '、'.join(m['steps'][k]['name'] for k in row['next'])
            detail = '假如已经' + done if done else '假如这几步都还没开始'
            if waiting and done:
                detail += '，还没做后面的事（' + waiting + '）'
            ask = m['result']['ask'].rstrip('。？?')
            intro += ['', '## 本轮只核对这一点', '', detail + '。' + ask + '？', '',
                      '能找到两套做法，只在这个阶段给出相反结果。请先核实上述情境和实际后果。']
            if r['optimal_one_step']:
                intro.append(f"按已生效处理还剩 {r['split']['yes']} 种，按未生效处理还剩 {r['split']['no']} 种。")
            if r['held']:
                intro.append('样例里暂缓处的取值只用来证明两边都说得通，不代表已经有答案。')
        if 'ranking_unknown' in r:
            intro.append('计数或选题未算完，不主张这一步能排除最多的候选。')
    return '\n'.join([*intro,'',*notices,''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path)
    ap.add_argument('--review',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--stages',type=int,default=256)
    ap.add_argument('--work',type=int,default=350000)
    ap.add_argument('--ms',type=int,default=6000)
    args = ap.parse_args()
    try:
        require(args.work>0 and 0<args.ms<=600000, '工作量应为正，时限 1 至 600000 毫秒')
        require(args.input.stat().st_size <= 2**20,'输入限 1 MiB')
        m = read(args.input)
        review = read(args.review) if args.review else None
        b = Budget(args.work,args.ms)
        try:
            r = solve(m,b,limit=args.stages,review=review)
        except (Limit,RecursionError) as ex:
            r = dict(status='unknown',reason=str(ex),input=digest(m),stage_limit=args.stages,adopted=False,frozen=False)
        if review:
            r['review_hash'] = digest(review)
        r.update(format='milestones-1',stats=b.stats(),modules={k:sha(HERE/(k+'.py')) for k in
                 'milestones upsets premises reply_review reply_binding review_scope spec_only contrast learn_rules finite_rules'.split()})
        r['seal'] = digest(r)
        human = page(m,r)
        args.out.mkdir(exist_ok=False, parents=True)
        for n, obj in [('input',m),('review',review),('stages',r)]:
            if obj is not None:
                (args.out/(n+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        (args.out/'scene.md').write_text(human,encoding='utf8')
        print(r['status'], r.get('open_count','-'), r.get('policy_count','-'))
        if r['status']=='unknown' or 'ranking_unknown' in r:
            return 3
        return int(r['status'] in ('conflict','unreachable','review'))
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, OSError) as ex:
        print('需要修订', ex, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
