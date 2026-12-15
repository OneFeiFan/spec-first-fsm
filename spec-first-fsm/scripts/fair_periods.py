"""Find a shortest observable difference between resetting and carrying counts."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from learn_rules import modules
from premises import Budget, Limit
from spec_only import digest, keys, label, require


SCOPE = ('两期名单固定，每次人人都能排，只排一人，优先排次数最少的人。'
         '没有替班、补休或其他排班限制。')


def validate(m, budget):
    keys(m, 'source anchor item probe')
    source, anchor, item = m['source'], m['anchor'], m['item']

    def name(x, limit=32):
        return (label(x) and len(x) <= limit and x == x.strip() and x.isprintable()
                and '?' not in x and '？' not in x)

    require(label(source) and len(source) <= 8192 and name(anchor, 256) and anchor in source
            and name(item) and item in anchor, '请提供原话和含分配对象的连续引文')
    p = m['probe']
    keys(p, 'period sizes eligible initial', 'order')
    require(name(p['period']) and p['eligible'] == 'all', '请注明周期，只能假设每次全员同等可选')
    sizes = p['sizes']
    require(isinstance(sizes, list) and 1 <= len(sizes) <= 64
            and all(type(k) is int and 1 <= k <= 1024 for k in sizes)
            and len(sizes) == len(set(sizes)), '每期总数须在 1 到 1024 之间，最多列 64 种不同总数')
    initial = p['initial']
    require(isinstance(initial, dict) and 1 <= len(initial) <= 64 and all(map(name, initial))
            and all(type(v) is int and abs(v) <= 10**6 for v in initial.values()),
            '请为 1 到 64 人各列一个起始差额，绝对值不超过一百万')
    if 'order' in p:
        order = p['order']
        require(isinstance(order, list) and len(order) == len(initial) and all(map(name, order))
                and set(order) == set(initial), '同数时的顺序须覆盖全员，每人恰好一次')
    budget.check(len(sizes) + len(initial))
    return sorted(sizes), p.get('order', sorted(initial))


def least(counts, people, budget):
    budget.check(len(people))
    low = min(counts.values())
    return [x for x in people if counts[x] == low]


def divergence(boundary, people, ordered, limit, budget):
    def side(counts, ties):
        return dict(before=counts, least=ties, options=ties[:1] if ordered else ties)

    reset = dict.fromkeys(people, 0)
    carry = boundary.copy()
    common = []
    for _ in range(limit):
        a, b = (least(c, people, budget) for c in (reset, carry))
        # When both are flat, any common continuation preserves the offset.
        # With open ties the first reset list already contains everyone.
        if len(a) == len(people) == len(b):
            return None
        if not ordered or a[0] != b[0]:
            return dict(common=common, index=len(common) + 1,
                        reset=side(reset, a), carry=side(carry, b))
        common.append(a[0])
        reset[a[0]] += 1
        carry[a[0]] += 1
    return None


def solve(m, budget):
    sizes, people = validate(m, budget)
    p = m['probe']
    ordered = 'order' in p
    result = dict(input=digest(m), basis='assumed', adopted=False, frozen=False,
                  anchor=m['anchor'], scope=SCOPE, probe=p,
                  observable='person' if ordered else 'candidates')
    counts, history = p['initial'].copy(), []
    best = None
    for size in sizes:
        if best and size + 1 >= best['length']:
            break
        while len(history) < size:
            # All choices of a tied minimum give the same multiset of
            # counts. One attainable first period suffices even for open ties.
            x = least(counts, people, budget)[0]
            counts[x] += 1
            history.append(x)
        step = divergence(counts, people, ordered, sizes[-1], budget)
        if step and (not best or size + step['index'] < best['length']):
            step['period_size'] = next(k for k in sizes if k >= step['index'])
            assigned = {x: counts[x] - p['initial'][x] for x in people}
            best = dict(length=size + step['index'], previous=history.copy(), assigned=assigned,
                        boundary=counts.copy(), following=step)
    if best:
        return dict(result, status='conditional', witness=best)
    return dict(result, status='same')


def page(m, r):
    if r['status'] == 'unknown':
        return '# 暂未算完\n\n' + r['reason'] + '。仍不知道换期会不会改变结果。\n'
    p = r['probe']
    people = p.get('order', sorted(p['initial']))

    def totals(d):
        return '、'.join(f'{x} {d[x]} 次' for x in people)

    lines = ['# 换期后轮到谁', '', f"线索取自“{r['anchor']}”。以下仅作假设，未采纳任何规则。", '',
             f"以{p['period']}为一期，只数{m['item']}。" + r['scope'],
             '同数时两期都按' + '、'.join(people) + '的顺序选。' if 'order' in p
             else '并列最少的人都可以选。这里只比较可选名单。']
    offset = any(p['initial'].values())
    if offset:
        lines.append('上期开头的相对次数为' + totals(p['initial']) + '。')
    else:
        lines.append('上期开头大家都从零算起。')
    if r['status'] == 'same':
        sizes = '、'.join(map(str, sorted(p['sizes'])))
        what = '实际排到的人' if 'order' in p else '可选名单'
        lines += ['', f'两期各自的总数可取 {sizes}。在这些条件下，换期清零和接着累计，{what}相同。']
        return '\n'.join(lines) + '\n'
    w = r['witness']
    step = w['following']
    lines += ['', f"假如上期一共排了 {len(w['previous'])} 次，一种排法是" + totals(w['assigned']) + '。']
    if offset:
        lines.append('算上起始差额，期末为' + totals(w['boundary']) + '。')
    if step['common']:
        lines.append('新一期两种算法开头都依次排' + '、'.join(step['common']) + '。')
    a, b = ('、'.join(step[k]['options']) for k in ('reset', 'carry'))
    choice = (f'重新计数排{a}，还是接着上期的次数排{b}' if 'order' in p
              else f'重新计数，{a}都能选，还是接着上期的次数，可选的只有{b}')
    lines += ['', f"**新一期第 {step['index']} 次，{choice}？**", '', '也可以另定做法，或先不决定。']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--work', type=int, default=150000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        require(args.work > 0 and 0 < args.ms <= 600000, '工作量须为正，时限为 1 到 600000 毫秒')
        require(args.input.stat().st_size <= 2 ** 20, '输入限 1 MiB')
        m = read(args.input)
        budget = Budget(args.work, args.ms)
        try:
            result = solve(m, budget)
        except Limit as exc:
            result = dict(status='unknown', input=digest(m), reason=str(exc), adopted=False, frozen=False)
        result.update(format='fair-periods-1', stats=budget.stats(), modules=modules('fair_periods'))
        result['seal'] = digest(result)
        content = page(m, result)
        args.out.mkdir(exist_ok=False, parents=True)
        for key, obj in (('input', m), ('fair-periods', result)):
            (args.out / (key + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                   encoding='utf8')
        (args.out / 'scene.md').write_text(content, encoding='utf8')
        print(result['status'])
        return 3 if result['status'] == 'unknown' else 0
    except (TypeError, ValueError, KeyError, IndexError, OSError, RecursionError) as exc:
        print('分配条件或输入输出有误', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
