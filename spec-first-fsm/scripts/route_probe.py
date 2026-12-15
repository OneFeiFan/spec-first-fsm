"""Find competing assignments of the same outward result without a menu of policies."""
from collections import Counter
import argparse
import importlib.util
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if __name__ == '__main__' and importlib.util.find_spec('z3') is None:
    py = Path.home() / '.codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe'
    if not py.exists() or py.resolve() == Path(sys.executable).resolve():
        sys.exit('需要安装 z3-solver 的 Python 环境')
    sys.exit(subprocess.call([str(py), '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(HERE))
import z3 as z
from contrast import read, sha
from premises import Budget, Limit
from relation_language import paths, traces, validate
from relation_solver import Context, Domain, at_most
from review_scope import check
from spec_only import digest, require


def _evidence(path, world, b):
    proofs = traces(world['facts'], path, b)
    return dict(path=list(path), results=sorted({xs[-1] for xs in proofs}), derivations=[list(xs) for xs in proofs])


def replay(kind, paths, world, b):
    rows = [_evidence(p, world, b) for p in paths]
    x = set(rows[0]['results'])
    if len(rows) == 2:
        y = set(rows[1]['results'])
        actual = ('different' if len(x) == len(y) == 1 else 'groups' if x and y else 'partial')
        require(x != y and kind == actual, '两种依据在重放时没有产生指定差异')
    else:
        double = any(n >= 2 for n in Counter(r[-1] for r in rows[0]['derivations']).values())
        require({'missing': not x, 'many': len(x) > 1, 'duplicate': double}[kind], '重放时未复现空缺或重叠')
    return dict(kind=kind, world=world, answers=rows)


def contrast(space, a, b):
    """Prefer a forced choice of one vs one. Record weaker distinctions only if necessary."""
    x, y = space.image(a), space.image(b)
    diff = z.Or(*(r != s for r, s in zip(x, y)))
    live = z.And(z.Or(*x), z.Or(*y))
    for kind, condition in [('different', z.And(diff, live, at_most(x, 1), at_most(y, 1))),
                            ('groups', z.And(diff, live)), ('partial', diff)]:
        world = space.smallest(condition)
        if world is not None:
            return replay(kind, (a, b), world, space.ctx.b)
    return None


def find(m, b, *, scope=2, hops=3, reuse=False, review=None):
    validate(m, b)
    require(type(hops) is int and 1 <= hops <= 6 and type(reuse) is bool, '搜索长度限 1 至 6 步，重复标记应为真假')
    require(type(scope) is int and 1 <= scope <= 4, '每类对象最多 1 至 4 个')
    anchors = [v['anchor'] for v in [m['task'], *m['links'].values(), *m.get('laws', [])]]
    gate = check(m, review, anchors)
    ctx = Context(b)
    result = dict(input=digest(m), scope=scope, hops=hops, reuse=reuse, frozen=False, adopted=False,
                  status='conditional', review=gate, paths=[], witnesses=[], not_found=[], same=[])
    if not gate['probe']:
        return dict(result, status='withheld', solver=ctx.stats())
    space = Domain(m, scope, ctx)
    if not ctx.sat(space.s):
        result['status'] = 'infeasible_here'
    else:
        routes = paths(m, hops, b, reuse=reuse)
        result['paths'] = [list(p) for p in routes]
        if not routes:
            result['status'] = 'unlinked'
        for a, c in combinations(routes, 2):
            example = contrast(space, a, c)
            if example is None:
                result['same'].append([list(a), list(c)])
            else:
                result['witnesses'].append(example)
        for p in routes:
            y = space.image(p)
            for kind, goal in [('missing', z.Not(z.Or(*y))), ('many', z.Not(at_most(y, 1))),
                               ('duplicate', space.duplicate(p))]:
                world = space.smallest(goal)
                if world is None:
                    result['not_found'].append(dict(path=list(p), kind=kind))
                else:
                    result['witnesses'].append(replay(kind, (p,), world, b))
        def rank(row):
            w = row['world']
            order = ('different', 'groups', 'partial', 'many', 'duplicate', 'missing')
            return order.index(row['kind']), sum(w['counts'].values()), sum(map(len, w['facts'].values()))
        result['witnesses'].sort(key=rank)
    b.check()
    result['solver'] = ctx.stats()
    return result


def _name(m, kind, i):
    return m['types'][kind] + '甲乙丙丁'[i]


def _path(m, p):
    return ' → '.join(('反查' if x.startswith('~') else '正查') + '「' +
                       m['links'][x.removeprefix('~')]['name'] + '」' for x in p)


def records(m, w):
    for k, entries in w['facts'].items():
        r = m['links'][k]
        for x, y in entries:
            yield f"{_name(m, r['from'], x)}的「{r['name']}」是{_name(m, r['to'], y)}"


def page(m, r):
    rule = '允许重复使用关系' if r.get('reuse') else '同一关系正反合计最多用一次'
    bound = f"每类对象至多 {r['scope']} 个，按 1 至 {r['hops']} 步查找，{rule}。"
    if r['status'] == 'unknown':
        return bound + '没有算完。尚不能排除其他归属。\n'
    notice = '\n'.join([r['review']['reason'], *r['review']['warnings']]) + '\n\n'
    if r['status'] == 'withheld':
        return notice
    if r['status'] == 'infeasible_here':
        return notice + bound + '在当前数量范围内连一个起点都构造不出来。请先查约束和范围。\n'
    if r['status'] == 'unlinked':
        return notice + bound + '按当前口径没找到连到结果的路径。先核实交给下一手的关系，再查步数与重复使用限制。\n'
    task = m['task']
    title = f"「{task['anchor']}」　从{m['types'][task['from']]}找到{m['types'][task['to']]}"
    out = ['# 待核实的归属', '', title, '', notice, bound,
           '下面每例均为假设。仅比较关系表，须另查真实流程可达性、来源与现行决定。', '',
           '## 先核对录入时的假设', '']
    limits = dict(one='恰好一个', lone='至多一个', some='至少一个', set='数量不限')
    for k, link in sorted(m['links'].items()):
        a, c = (limits[link.get(field, 'set')] for field in ('out', 'back'))
        out.append(f"- 「{link['anchor']}」暂按{link['name']}正查{a}、反查{c}处理。")
    for law in m.get('laws', []):
        op = dict(equal='相同', subset='左边包含于右边', disjoint='没有共同项')[law['op']]
        out.append(f"- 「{law['anchor']}」暂按{_path(m,law['left'])}与{_path(m,law['right'])}的结果{op}处理。")
    out.append('')
    if not r['witnesses']:
        out.append('范围内没找到区分例或数量异常。关系与规则的完整性仍待核实。')
    labels = dict(different='两种依据各找到一个，结果不同', groups='两边都找得到，范围不同',
                  partial='一边找不到', many='一条依据找到多个结果',
                  missing='有起点却找不到结果', duplicate='同一结果有多条来路，计数单位待核实')
    for i, row in enumerate(r['witnesses'], 1):
        out += [f"## {i}. {labels[row['kind']]}", '', f"从{_name(m,task['from'],0)}出发。假如只有以下关系，其他均为空。"]
        out.extend('- ' + f for f in records(m, row['world']))
        out.append('')
        for a in row['answers']:
            names = '、'.join(_name(m, task['to'], k) for k in a['results']) or '没有对应项'
            out.append(f"- 按{_path(m, a['path'])}得到{names}")
        if i == 1 and row['kind'] == 'different':
            options = [_name(m, task['to'], a['results'][0]) for a in row['answers']]
            out += ['', f"可改写为一问。{task['ask'].rstrip('。？?')}，选{options[0]}、{options[1]}，还是另有做法？"]
        out.append('')
    return '\n'.join(out) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--review', type=Path)
    ap.add_argument('--scope', type=int, default=2)
    ap.add_argument('--hops', type=int, default=3)
    ap.add_argument('--reuse', action='store_true')
    ap.add_argument('--work', type=int, default=250000)
    ap.add_argument('--ms', type=int, default=6000)
    args = ap.parse_args()
    try:
        require(0 < args.ms <= 600000 and args.work > 0, '时间限 1 至 600000 毫秒，工作预算应为正')
        require(args.input.stat().st_size <= 2 ** 20, '关系输入限 1 MiB')
        m = read(args.input)
        review = read(args.review) if args.review else None
        b = Budget(args.work, args.ms)
        try:
            r = find(m, b, scope=args.scope, hops=args.hops, reuse=args.reuse, review=review)
        except (Limit, RecursionError) as ex:
            r = dict(status='unknown', reason=str(ex), input=digest(m), scope=args.scope, hops=args.hops,
                     reuse=args.reuse, frozen=False, adopted=False)
        r['stats'], r['format'], r['z3'] = b.stats(), 'route-probe-2', z.get_version_string()
        r['modules'] = {p:sha(HERE / (p + '.py')) for p in
                        'route_probe relation_solver relation_language premises spec_only contrast reply_review review_scope reply_binding'.split()}
        if review:
            r['review_hash'] = digest(review)
        r['seal'] = digest(r)
        human = page(m, r)
        args.out.mkdir(exist_ok=False, parents=True)
        for k, obj in [('input', m), ('routes', r), ('review', review)]:
            if obj is None:
                continue
            (args.out / (k + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        (args.out / 'scene.md').write_text(human, encoding='utf-8')
        print(r['status'], len(r.get('witnesses', [])))
        return 3 if r['status'] == 'unknown' else int(r['status'] not in ('conditional','withheld'))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError) as ex:
        print('需要修订', ex, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
