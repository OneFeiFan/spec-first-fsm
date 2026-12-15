"""Separate necessary differences between two memory designs from arbitrary implementation choices."""
import argparse
import importlib.util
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
from contrast import read
from learn_rules import modules, potential
from memory_access import _constrain, _projector, compress, replay_plan
from memory_behavior import audit, distinguish
from memory_evidence import histories, project
from memory_fit import Checks, Fit
from memory_learn import _history, _label
from premises import Budget, Limit
from spec_only import digest, label, require


def _common(left, right, b):
    """Existential parameters and a closed inductive relation for all successful histories."""
    solver = z.Solver()
    solver.add(*left.solver.assertions(), *right.solver.assertions())
    pairs = [(x, y) for x in range(left.k) for y in range(right.k)]
    b.check(len(left.graph) * len(pairs))
    related = {(s, x, y): z.Bool(f'r{i}_{x}_{y}') for i, s in enumerate(left.graph) for x, y in pairs}
    solver.add(related[left.start, 0, 0])
    for s, actions in left.graph.items():
        bits = project(left.fields, s)
        prior = project(left.updates, s)
        for x, y in pairs:
            here = related[s, x, y]
            b.check(len(actions) * (1 + len(pairs)))
            for a, post in actions.items():
                active = here
                if a == left.target:
                    ok = left.allow[bits][x]
                    solver.add(z.Implies(here, ok == right.allow[bits][y]))
                    active = z.And(here, ok)
                dx, dy = left.delta[a, prior][x], right.delta[a, prior][y]
                for i, j in pairs:
                    solver.add(z.Implies(z.And(active, dx == i, dy == j), related[post, i, j]))
    if not left.checks.sat(solver):
        return None
    model = solver.model()
    return [fit.candidate(model) for fit in (left, right)]


def _possible(fit, steps, value):
    """Can one side realize this particular answer along the chosen trace?"""
    reached = [z.BoolVal(q == 0) for q in range(fit.k)]
    state = fit.start
    for n, a in enumerate(steps):
        fit.b.check(1 + fit.k ** 2)
        bits = project(fit.fields, state)
        if a == fit.target:
            allow = fit.allow[bits]
            expected = n + 1 != len(steps) or value
            reached = [z.And(v, test == expected) for v, test in zip(reached, allow)]
        if n + 1 == len(steps):
            break
        before = project(fit.updates, state)
        delta = fit.delta[a, before]
        reached = [z.Or(*(z.And(v, d == j) for v, d in zip(reached, delta))) for j in range(fit.k)]
        state = fit.graph[state][a]
    solver = fit.solver
    solver.push()
    try:
        solver.add(z.Or(*reached))
        if fit.checks.sat(solver):
            return fit.candidate()
        return None
    finally:
        solver.pop()


def _cross(m, fits, seeds, depth, b, report):
    """The shortest cross-family disagreement must separate a seed on one side
    from some member on the opposite side, by transitivity of prefix equality.
    """
    best = None
    for i, fit in enumerate(fits):
        ref = seeds[1 - i]
        progress = {}
        report.append(progress)
        try:
            other, length = fit.frontier(ref, depth if not best else best[0] - 1, progress)
        except Limit:
            if best and progress.get('compared_through', -1) >= best[0] - 1:
                continue
            raise
        if other is None:
            continue
        machines = [other, ref] if i == 0 else [ref, other]
        diff = distinguish(m, *machines, b)
        require(diff and len(diff['steps']) == length, '跨方案最早分歧未能重放')
        best = length, diff, machines
        if length == 1:
            break
    return best


def compare(m, b, *, size, left, right, depth=24):
    require(type(size) is int and 1 <= size <= 32 and type(depth) is int and depth > 0,
            '请输入合理的记忆状态上限和正整数深度')
    for group in (left, right):
        require(isinstance(group, list) and all(map(label, group)) and len(group) == len(set(group)),
                '按动作和字段列出各个读取位置，不能重复')
    require(set(left) != set(right), '请选择两种不同的读取方案')
    catalog = {}
    for code in sorted(set(left + right)):
        a, _, f = code.partition(':')
        require(a in m['actions'] and f in m['facts'], '读取位置应为动作编号和事实编号，用冒号分隔')
        catalog[code] = dict(event=a, field=f)
    settings = [sorted(left), sorted(right)]
    result = dict(input=digest(m), settings=settings, size=size, status='unknown', complete=False,
                  adopted=False, frozen=False, depth=depth, frontier=[])
    checks = Checks(b)
    try:
        h = histories(m, b, updates=sorted({v['field'] for v in catalog.values()}))
        if h['issues'] or not h['observations']:
            result.update(status='revise', reason='先校对当前材料，不能用相同前缀的相反结果或空观察比较方案')
            return result
        visible = potential(m, h['target'], b)
        fits, projections, seeds = [], [], []
        infeasible = []
        for i, reads in enumerate(settings):
            fit = Fit(m, h, visible, size, checks, tag=f'side{i}_')
            fields, projection = _projector(fit, catalog, reads)
            _constrain(fit, projection)
            fits.append(fit)
            projections.append((fields, projection))
            if checks.sat(fit.solver):
                seeds.append(fit.candidate())
            else:
                infeasible.append(i)
        if infeasible:
            result.update(status='infeasible', cannot_fit=infeasible, complete=True)
            return result

        def certify(index, machine):
            evidence = audit(m, machine, b)
            short = compress(machine, *projections[index], b)
            replay_plan(m, short, b)
            return dict(evidence=evidence, program=short)

        common = _common(*fits, b)
        result['common_possible'] = common is not None
        if common:
            require(distinguish(m, *common, b) is None, '共同实现的输出不等价')
            result['agreement'] = [certify(i, g) for i, g in enumerate(common)]
        found = _cross(m, fits, common or seeds, depth, b, result['frontier'])
        if not found:
            require(common, '无共同实现却未找到差异')
            result.update(status='same_only', complete=True)
            return result

        length, diff, pair = found
        choices = []
        for i, name in enumerate(('left', 'right')):
            choice = diff[name][-1]['allow']
            possible = {str(choice).lower(): certify(i, pair[i])}
            other = _possible(fits[i], diff['steps'], not choice)
            if other:
                possible[str(not choice).lower()] = certify(i, other)
            choices.append(possible)
        forces = set(choices[0]).isdisjoint(choices[1])
        require(not forces or not common, '具有共同实现的方案不可能对同一问题给出互斥结果')
        result.update(status='both' if common else 'must_differ', complete=True,
                      question=dict(steps=diff['steps'], length=length, answers=choices,
                                    forces_design=forces, trace=diff))
    except (Limit, RecursionError) as exc:
        result.update(status='unknown', reason=str(exc) or '尚未查完')
    finally:
        result['checks'] = checks.stats()
    return result


def page(m, r):
    if not r['complete']:
        return '这次比较尚未完成。' + r['reason'] + '\n'
    if r['status'] == 'infeasible':
        return '至少一边不能解释全部已知记录。先检查读取范围和记忆上限。\n'
    if r['status'] == 'same_only':
        return '在本次记忆与读字段范围内，两边所有可行做法在每条操作历史上的结果相同。\n'
    q = r['question']
    lead = _history(m, q['steps'][:-1])
    ask = _label(m, q['steps'][-1])
    note = ('两种方案都可以做成同样的对外行为，也可以做出不同结果。'
            if r['common_possible'] else '不论怎样补全，两边总会有某些操作顺序给出不同结果。')
    lines = [note, '', ('假如先' + lead + '。' if lead else '从同一起点直接办理。') + '现在能否' + ask + '？', '']
    for i, answers in enumerate(q['answers']):
        options = '、'.join('允许' if v == 'true' else '拒绝' for v in sorted(answers))
        lines.append(f'- 方案 {i+1} 可给出的结果为' + options + '。')
    lines += ['', '回答这一问就能区分这两种方案。' if q['forces_design'] else
              '这一问能区分具体做法，但有些答案在两种方案下都成立。']
    return '\n'.join(lines) + '\n'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('model', type=Path)
    cli.add_argument('--states', type=int, required=True)
    cli.add_argument('--left', action='append', default=[])
    cli.add_argument('--right', action='append', default=[])
    cli.add_argument('--depth', type=int, default=24)
    cli.add_argument('--work', type=int, default=600000)
    cli.add_argument('--ms', type=int, default=10000)
    cli.add_argument('--out', type=Path, required=True)
    args = cli.parse_args()
    try:
        m, b = read(args.model), Budget(args.work, args.ms)
        r = compare(m, b, size=args.states, left=args.left, right=args.right, depth=args.depth)
        r.update(format='memory-compare-1', z3=z.get_version_string(), stats=b.stats(),
                 modules=modules('memory_compare', 'memory_access', 'memory_learn', 'memory_behavior',
                                 'memory_fit', 'memory_evidence', 'memory_names', 'correction_sets', 'reconcile'))
        r['seal'] = digest(r)
        args.out.mkdir(exist_ok=False, parents=True)
        for name, obj in [('input', m), ('comparison', r)]:
            (args.out / (name + '.json')).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n',
                                                     encoding='utf8')
        (args.out / 'scene.md').write_text(page(m, r), encoding='utf8')
        print(r['status'], r['stats'])
        return dict(same_only=0, both=0, must_differ=0, infeasible=1, revise=1, unknown=3)[r['status']]
    except (ValueError, OSError, AttributeError, TypeError, KeyError, IndexError, z.Z3Exception) as e:
        print('需要复核两种方案', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
