"""Which successful operations would have to read pre-state fields for a given memory cap?"""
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
from correction_sets import enumerate_corrections
from learn_rules import after, modules, permitted, potential
from memory_behavior import audit
from memory_evidence import histories, project
from memory_fit import Checks, Fit
from memory_learn import _label
from premises import Budget, Limit
from spec_only import digest, require


def _relevant(m, h, b):
    """One constant value on all exercised successful prefixes cannot split those prefixes."""
    seen = {a: set() for a in m['actions']}
    for i, edges in enumerate(h['edges']):
        b.check(1 + len(edges))
        for a in edges:
            seen[a].add(h['update_before'][i])
    catalog = {}
    for a, values in sorted(seen.items()):
        for j, field in enumerate(h['update_fields']):
            b.check(1 + len(values))
            if len({bits[j] for bits in values}) == 2:
                catalog[a + ':' + field] = dict(event=a, field=field)
    return catalog


def _projector(fit, catalog, reads):
    selected = {a: [] for a in fit.events}
    for code in sorted(reads):
        row = catalog[code]
        selected[row['event']].append(row['field'])
    indices = {a: [fit.updates.index(k) for k in fields] for a, fields in selected.items()}
    return selected, lambda a, bits: ''.join(bits[j] for j in indices[a])


def _constrain(fit, projection):
    """Define a function of the selected bits by identifying each full row with its representative."""
    groups = {}
    for (a, bits), variables in fit.delta.items():
        fit.b.check(fit.k + len(bits))
        key = a, projection(a, bits)
        if key not in groups:
            groups[key] = variables
        else:
            fit.solver.add(*(x == y for x, y in zip(variables, groups[key])))


def compress(machine, selected, projection, b):
    result = {a: dict(read=fields, table={}) for a, fields in selected.items()}
    for a, full in machine['delta'].items():
        for bits, values in full.items():
            b.check(len(bits) + len(values))
            table = result[a]['table']
            # A candidate may not look up a forbidden field even to fetch
            # a table row with the same result. Export only the projection.
            require(table.setdefault(projection(a, bits), values) == values, '更新表仍依赖未授权的字段')
    return dict(size=machine['size'], target=machine['target'], features=machine['features'],
                allow=machine['allow'], operations=result)


def replay_plan(m, compact, b):
    """Check training evidence using only the projected columns, never the full-field table."""
    for ex in m['examples']:
        if ex['status'] != 'given':
            continue
        state, q = frozenset(m['initial']), 0
        for i, a in enumerate(ex['trace']):
            b.check(1 + len(state))
            ok = permitted(m['actions'][a], state)
            if ok and a == compact['target']:
                ok = compact['allow'][project(compact['features'], state)][q]
            require(ok == (i + 1 < len(ex['trace']) or ex['allow']), '缩减读权限后无法重放给定历史')
            if ok:
                update = compact['operations'][a]
                q = update['table'][project(update['read'], state)][q]
                state = after(m['actions'][a], state)
    return True


def diagnose(m, b, *, size, fields, limit=16):
    require(type(size) is int and 1 <= size <= 32 and fields, '指定 1 到 32 个记忆状态和待试的字段')
    checks = Checks(b)
    result = dict(status='unknown', input=digest(m), size=size, fields=fields,
                  adopted=False, frozen=False, complete=False, solutions=[])
    try:
        h = histories(m, b, updates=fields)
        if h['issues'] or not h['observations']:
            result.update(status='revise', reason=h['issues'][0]['reason'] if h['issues'] else '没有给定的办理结果')
            return result
        catalog = result['catalog'] = _relevant(m, h, b)
        fit = Fit(m, h, potential(m, h['target'], b), size, checks)
        result['target_fields'] = h['features']
        result['assumptions'] = h['assumptions']

        def oracle(kept):
            gains = catalog.keys() - kept
            selected, projection = _projector(fit, catalog, gains)
            fit.solver.push()
            try:
                _constrain(fit, projection)
                if not checks.sat(fit.solver):
                    return False, dict(reads=sorted(gains), outcome='unsat')
                full = fit.candidate()
                verdict = audit(m, full, b)
                compact = compress(full, selected, projection, b)
                require(replay_plan(m, compact, b), '压缩读字段后缺少证据')
                return True, dict(reads=sorted(gains), outcome='sat', program=compact, evidence=verdict)
            finally:
                fit.solver.pop()

        search = enumerate_corrections(dict.fromkeys(catalog, 1), oracle, b, limit=limit)
        result.update(calls=search['calls'], complete=search['complete'], cores=search['cores'])
        if search['status'] == 'consistent':
            result.update(status='sufficient', solutions=[dict(**search['witness'], without={})])
        elif search['status'] == 'conflict':
            result.update(status='insufficient', even_with_all=search['conflict_reason'])
        else:
            result['status'] = 'alternatives' if search['complete'] else search['status']
            for row in search['repairs']:
                result['solutions'].append(dict(**row['witness'], without=row['restore_conflicts']))
            if not search['complete']:
                result['reason'] = search['reason']
        if result['complete'] and result['solutions']:
            result['required_in_every_solution'] = sorted(set.intersection(
                *(set(item['reads']) for item in result['solutions'])))
    except (Limit, RecursionError) as ex:
        result.update(complete=False, status='unknown', reason=str(ex) or '尚未完成')
    finally:
        result['checks'] = checks.stats()
    return result


def page(m, r):
    title = '# ' + str(r['size']) + ' 个记忆状态够不够\n\n'
    if not r['complete'] or r['status'] == 'revise':
        return title + r.get('reason', '尚未查完') + '。不能据此确定读取范围。\n'
    if r['status'] == 'insufficient':
        return title + '即使允许读取本次列出的全部操作前字段，也无法解释所有已知记录。\n'
    if r['status'] == 'sufficient':
        return title + '不增加读取范围就能解释已知记录。其他操作顺序的结果可能仍有分歧。\n'

    def say(code):
        row = r['catalog'][code]
        return ('在“' + _label(m, row['event']) + '”成功时，能读到操作前的“' +
                _label(m, row['field'], fact=True) + '”')

    lines = ['以下每一种办法都能解释给定的记录。只讨论更新记忆所需的信息。', '']
    for i, row in enumerate(r['solutions'], 1):
        lines.append(f'{i}. ' + '，并且'.join(map(say, row['reads'])) + '。')
    common = r['required_in_every_solution']
    if not common:
        lines += ['', '没有哪一个读取位置对每套办法都必不可少。']
    ask = (common or r['solutions'][0]['reads'])[0]
    lines += ['', '先核实一件事。' + say(ask) + '吗？',
              '', '没有改变任何真实权限。不同办法对未列过的历史仍可能作出不同决定。']
    return title + '\n'.join(lines) + '\n'


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('model', type=Path)
    cli.add_argument('--states', required=True, type=int)
    cli.add_argument('--try-field', required=True, action='append')
    cli.add_argument('--limit', type=int, default=16)
    cli.add_argument('--work', type=int, default=600000)
    cli.add_argument('--ms', type=int, default=10000)
    cli.add_argument('--out', required=True, type=Path)
    args = cli.parse_args()
    try:
        m, b = read(args.model), Budget(args.work, args.ms)
        r = diagnose(m, b, size=args.states, fields=args.try_field, limit=args.limit)
        r.update(format='memory-access-1', z3=z.get_version_string(), stats=b.stats(),
                 modules=modules('memory_access', 'memory_learn', 'memory_behavior', 'memory_fit',
                                 'memory_evidence', 'memory_names', 'correction_sets', 'reconcile'))
        r['seal'] = digest(r)
        args.out.mkdir(exist_ok=False, parents=True)
        for name, obj in [('input', m), ('access', r)]:
            (args.out / (name + '.json')).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n',
                                                     encoding='utf8')
        (args.out / 'scene.md').write_text(page(m, r), encoding='utf8')
        print(r['status'], len(r['solutions']), 'proposals', r['stats'])
        return dict(sufficient=0, alternatives=0, insufficient=1, revise=1, unknown=3, partial=3)[r['status']]
    except (ValueError, OSError, AttributeError, TypeError, KeyError, IndexError, z.Z3Exception) as e:
        print('需要核对材料', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
