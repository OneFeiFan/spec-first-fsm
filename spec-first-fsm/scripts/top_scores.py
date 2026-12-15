"""Find finite score differences for top-K sums with a local segment multiplier."""
import argparse
from itertools import product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from learn_rules import check_quote, modules
from premises import Budget, Limit
from spec_only import digest, keys, label, require


def validate(m, budget):
    keys(m, 'source top', 'change fixed')

    def anchor(source, quote):
        require(label(source) and len(source) <= 8192 and label(quote), '需原话和连续引文，原话限 8192 字')
        check_quote(source, quote, budget)

    t = m['top']
    keys(t, 'period owner measure group k anchor')
    require(type(t['k']) is int and 1 <= t['k'] <= 32, '取用组数限 1 到 32')
    for key in ('period', 'owner', 'measure', 'group', 'anchor'):
        anchor(m['source'], t[key])
    require(t['group'] in t['anchor'], '取用依据须含分组单位')
    if 'change' in m:
        c = m['change']
        keys(c, 'source effective segment apply_to factor anchor')
        require(c['apply_to'] == 'segment', '只能对指定分段乘倍数')
        require(type(c['factor']) is int and 2 <= c['factor'] <= 1000, '加成倍数限 2 到 1000 的整数')
        for key in ('effective', 'segment', 'anchor'):
            anchor(c['source'], c[key])
        require(c['segment'] in c['anchor'], '倍数依据须含适用分段')

    fixed = m.get('fixed', {})
    keys(fixed, '', 'short order tie')
    options = dict(short=('cap', 'minimum'), order=('raw', 'weighted'), tie=('earlier', 'later'))
    for key, rule in fixed.items():
        keys(rule, 'value anchor')
        require(rule['value'] in options[key], '不支持的固定规则')
        require(key == 'short' or 'change' in m, '排序和并列约束仅用于变更后')
        quote = rule['anchor']
        require(label(quote), '固定规则需要连续引文')
        anchor(m['source'] if quote in m['source'] else m.get('change', {}).get('source'), quote)
    return {key: rule['value'] for key, rule in fixed.items()}


def group(plain, marked, factor):
    """Each component is the sum of its own disjoint segments within the group."""
    return dict(plain=plain, marked=marked, raw=plain + marked, weighted=plain + factor * marked)


def score(groups, k, order='raw', tie='earlier', short='cap', final='weighted'):
    if len(groups) < k and short == 'minimum':
        return dict(eligible=False, selected=[], score=None)
    ranked = sorted(range(len(groups)), key=lambda i: (-groups[i][order], i if tie == 'earlier' else -i))
    chosen = ranked[:k]
    return dict(eligible=True, selected=sorted(i + 1 for i in chosen), score=sum(groups[i][final] for i in chosen))


def contrasts(k, factor, fixed, budget):
    """Exchange one pair at the cutoff. The common prefix always stays selected."""
    out = {}
    for a, b in product(range(1, 4), repeat=2):
        budget.check(k + 1)
        # Strictly above both raw totals. Even if b is boosted past this
        # prefix, a remains below it, so the contest still costs one slot.
        head = group(max(a, b) + 1, 0, factor)
        groups = [head] * (k - 1) + [group(a, 0, factor), group(0, b, factor)]
        early, late = score(groups, k), score(groups, k, tie='later')
        if early['score'] != late['score']:
            if 'tie' not in out and 'tie' not in fixed and fixed.get('order') != 'weighted':
                old = {tie: score(groups, k, tie=tie, final='raw') for tie in ('earlier', 'later')}
                out['tie'] = dict(groups=groups, before=old, earlier=early, later=late)
        elif 'order' not in out and 'order' not in fixed:
            weighted = score(groups, k, order='weighted')
            if early['score'] != weighted['score']:
                out['order'] = dict(groups=groups, before=score(groups, k, final='raw'),
                                    raw=early, weighted=weighted, proposal='weighted')
    return out


def solve(m, budget):
    fixed = validate(m, budget)
    k, factor = m['top']['k'], m.get('change', {}).get('factor', 1)
    r = dict(status='conditional', input=digest(m), adopted=False, frozen=False,
             basis='assumed', fixed=fixed, scope='同一人同一期，非空组可相互独立，分段不重叠，按组选取并加总。')
    plain = group(1, 0, factor)
    if 'short' not in fixed:
        for n in range(1, k):
            budget.check(n)
            groups = [plain] * n
            cap, minimum = score(groups, k), score(groups, k, short='minimum')
            if cap['eligible'] != minimum['eligible']:
                r['short'] = dict(groups=groups, cap=cap, minimum=minimum)
                break
    budget.check(k)
    groups = [plain] * (k - 1) + [group(1, int('change' in m), factor)]
    r['exact'] = dict(groups=groups, before=score(groups, k, final='raw'), after=score(groups, k))
    if 'change' in m:
        r.update(contrasts(k, factor, fixed, budget))
    return r


def page(m, r):
    if r['status'] == 'unknown':
        return '# 暂未算完\n\n' + r['reason'] + '。不能判定是否有分歧。\n'
    t = m['top']
    k, unit = t['k'], t['group']
    lines = ['# 取哪些组，最后算多少', '', '原话“' + m['source'] + '”', '',
             '以下为假设。' + r['scope'] + '统一' + t['measure'] + '的单位，组号按时间先后排列。']
    if 'change' in m:
        c = m['change']
        lines += ['', '补充“' + c['source'] + '”',
                  f"“{c['effective']}”只给“{c['segment']}”乘 {c['factor']}。同组其余部分照原数计。"]
    for rule in m.get('fixed', {}).values():
        lines.append('沿用“' + rule['anchor'] + '”。')
    if 'short' in r:
        ex = r['short']
        n = len(ex['groups'])
        lines += ['', '## 组数不足', '',
                  f"假如这期只有 {n} {unit}有记录，合计 {ex['cap']['score']}。"
                  f"把 {k} {unit}当上限，可以参评。若须满 {k} {unit}才有资格，这期就没有成绩。"]
    exact = r['exact']
    lines += ['', f'## 正好 {k} {unit}', '']
    if 'change' in m:
        rest = f"前 {k-1} 组各有普通部分 1。" if k > 1 else ''
        lines.append(rest + f"最后一组有普通和加成部分各 1，计 1 + 1 × {c['factor']} = "
                     f"{exact['groups'][-1]['weighted']}。"
                     f"总分从 {exact['before']['score']} 变成 {exact['after']['score']}。")
    else:
        lines.append(f"各组都是 1，总分 {exact['before']['score']}。")

    def scene(ex):
        numbers = [str(g['raw']) + ('（加成）' if g['marked'] else '') for g in ex['groups']]
        return '假如各组按先后为 ' + '、'.join(numbers) + '，最后一组全部符合加成条件。'

    def picked(row):
        return '取第 ' + '、'.join(map(str, row['selected'])) + f" 组，得 {row['score']}"

    if 'order' in r:
        ex = r['order']
        lines += ['', '## 倍数影响谁入选', '', scene(ex),
                  '先按实际' + t['measure'] + '挑选，再按段计分，' + picked(ex['raw']) + '。',
                  '若改为按加成后的数挑选，' + picked(ex['weighted']) + '。这要另行确认。']
    if 'tie' in r:
        ex = r['tie']
        lines += ['', '## 仍按实际' + t['measure'] + '挑选时，最后一个名额并列', '', scene(ex),
                  f"变更前，取较早或较晚的一组都是 {ex['before']['earlier']['score']}。"
                  '变更后，优先较早的，' + picked(ex['earlier']) + '。优先较晚的，' + picked(ex['later']) + '。']
    return '\n'.join(lines + ['', '仅供核对，未采纳任何新规则。', ''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--work', type=int, default=150000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        require(args.work > 0 and 0 < args.ms <= 600000, '工作预算须为正，时限为 1 到 600000 毫秒')
        require(args.input.stat().st_size <= 2 ** 20, '输入限 1 MiB')
        m = read(args.input)
        budget = Budget(args.work, args.ms)
        try:
            result = solve(m, budget)
        except Limit as exc:
            result = dict(status='unknown', input=digest(m), reason=str(exc), adopted=False, frozen=False)
        result.update(format='top-scores-1', stats=budget.stats(), modules=modules('top_scores'))
        result['seal'] = digest(result)
        content = page(m, result)
        args.out.mkdir(exist_ok=False, parents=True)
        for key, obj in (('input', m), ('scores', result)):
            (args.out / (key + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                   encoding='utf8')
        (args.out / 'scene.md').write_text(content, encoding='utf8')
        print(result['status'])
        return 3 if result['status'] == 'unknown' else 0
    except (ValueError, TypeError, KeyError, IndexError, OSError, RecursionError) as exc:
        print('取用条件或输入输出有误', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
