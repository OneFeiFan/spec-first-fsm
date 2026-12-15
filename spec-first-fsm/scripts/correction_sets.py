"""Ordered minimal repairs of monotone infeasibility, with a reconcile.py adapter.

This is a diagnostic. It never changes the inputs or adopts a business rule.
"""
import argparse
import heapq
import itertools
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contrast import read
from premises import Budget, Limit
from reconcile import names, validate
from reply_review import clause, tentative_text
from spec_only import digest, keys, label, require


def enumerate_corrections(costs, oracle, budget, *, limit=None):
    """Enumerate inclusion-minimal drops in (cost, count, IDs) order.

    costs maps optional IDs to positive integers. The deterministic oracle is
    called with a frozenset of retained IDs and returns (True, witness),
    (False, reason), or (None, unknown_reason). Its fixed constraints never
    change. Feasibility MUST be preserved by dropping more optional IDs.
    A Budget or compatible object charges check(n) and may raise Limit.
    """
    require(isinstance(costs, dict) and
            all(label(k) and type(v) is int and v > 0 for k, v in costs.items()),
            '每个可撤销编号都须明确给出正整数代价')
    require(limit is None or (type(limit) is int and limit > 0), '方案数上限须为正整数')
    universe = frozenset(costs)
    cache, found, cores = {}, [], []
    out = dict(complete=False, repairs=[], cores=[], calls=0)

    def result(status, **extra):
        return dict(out, status=status, complete=status not in ('unknown', 'partial'), **extra)

    def check(kept):
        budget.check()
        if kept not in cache:
            out['calls'] += 1
            ok, evidence = oracle(kept)
            budget.check()
            if ok is None:
                raise Limit(str(evidence) or '可行性尚无结论')
            require(type(ok) is bool, '判断器只能返回真、假或未知')
            cache[kept] = ok, evidence
        return cache[kept]

    def shrink(kept):
        current = kept
        for k in sorted(kept):
            trial = current - {k}
            if not check(trial)[0]:
                current = trial
        require(current, '前提不变却在清空可变项后产生冲突，请检查判断器')
        cores.append(current)
        out['cores'].append(dict(kept=sorted(current), reason=check(current)[1]))
        return current

    try:
        base_ok, base_evidence = check(frozenset())
        if not base_ok:
            return result('conflict', conflict_reason=base_evidence)
        ok, witness = check(universe)
        if ok:
            return result('consistent', witness=witness)
        queue, seen = [(0, 0, ())], {frozenset()}
        while queue:
            cost, _, ids = heapq.heappop(queue)
            drop = frozenset(ids)
            budget.check(len(found) + len(cores) + 1)
            if any(already <= drop for already in found):
                continue
            if limit is not None and len(found) >= limit:
                raise Limit('达到方案数上限，尚未检查其余分支')
            kept = universe - drop
            # A known relative MUS fully present here is already a proof of
            # conflict. Every feasible descendant must hit it at least once.
            conflict = next((c for c in cores if c <= kept), None)
            if conflict is None:
                ok, witness = check(kept)
                if ok:
                    # Recheck every restoration, retaining a reason for each.
                    # Under monotonicity this also excludes every proper subset.
                    necessity = {}
                    for k in ids:
                        feasible, reason = check(kept | {k})
                        require(not feasible, '恢复单项仍可行，不能证明极小性，请检查判断器的单调性')
                        necessity[k] = reason
                    found.append(drop)
                    out['repairs'].append(dict(drop=list(ids), cost=cost, witness=witness,
                                                restore_conflicts=necessity))
                    continue
                conflict = shrink(kept)
            for k in sorted(conflict):
                budget.check(len(drop) + 1)
                child = drop | {k}
                if child not in seen:
                    seen.add(child)
                    heapq.heappush(queue, (cost + costs[k], len(child), tuple(sorted(child))))
        return result('repairs')
    except (Limit, TimeoutError, RecursionError) as exc:
        return result('partial' if found else 'unknown', reason=str(exc) or '检查超出预算')


def _check_sources(model):
    """Do not allow a short quote to discard an adjacent uncertainty marker."""
    data = model['data']
    sources = {'opening': data['opening'], **{t['id']: t['reply'] for t in data['turns']}}
    prior = {}
    for r in model['rules']:
        prior[r['id']] = r
        if r['status'] in ('given', 'withdraw'):
            for ref in r['basis']:
                text, q = sources[ref['turn']], ref['quote']
                pos = text.find(q)
                while pos >= 0:
                    require(not tentative_text(clause(text, pos, pos + len(q))),
                            '引文所在分句带有未定措辞，请保留暂定或补充独立依据')
                    pos = text.find(q, pos + 1)
        for old in r.get('replaces', []):
            require(names(prior[old]['test']) <= names(r['test']),
                    '替代只覆盖旧规则的一部分，请先拆分并保留仍有效的部分')
            require(not (prior[old]['status'] == 'given' and r['status'] == 'defer'),
                    '暂缓不自动撤销已确认条件，需要另行说明原决定是否失效')


def _conflict(ids, violations, budget):
    """One minimal subset covering the failure of every allowed assignment."""
    left = frozenset(ids)
    for k in sorted(ids):
        budget.check(1 + len(violations))
        if all(row & (left - {k}) for row in violations):
            left -= {k}
    return sorted(left)


def _table(model, active, funcs, mutable, budget, report):
    given = frozenset(report['given'])
    locked = frozenset(report['locked'])
    held = report['held']
    axes = sorted(model['axes'])
    if len(axes) > 18:
        raise Limit('二值决定超过 18 个，请分开审阅相互独立的决定')
    groups, violations = {}, set()
    included = given | locked | mutable
    # A deferral never forces its truth value. Every combination of parked
    # decisions allowed by the confirmed rules must remain available.
    for bits in itertools.product((False, True), repeat=len(axes)):
        budget.check(1 + len(active))
        world = dict(zip(axes, bits))
        failed = frozenset(k for k in included if not funcs[k](world))
        if failed & given:
            violations.add(failed & given)
            continue
        key = tuple(world[k] for k in held)
        groups.setdefault(key, {}).setdefault(failed, bits)
    report['preserved_projections'] = len(groups)
    if not groups:
        core = _conflict(given, violations, budget)
        return None, dict(kind='given_conflict', given_core=core)

    def oracle(kept):
        witnesses = []
        for scenario, cases in groups.items():
            budget.check()
            for failed, bits in cases.items():
                budget.check()
                if failed.isdisjoint(locked | kept):
                    if len(witnesses) < 3:
                        witnesses.append(dict(zip(axes, bits)))
                    break
            else:
                reason = dict(kind='proposal_conflict', held=dict(zip(held, scenario)))
                if not kept:
                    reason.update(kind='locked_conflict', locked_core=_conflict(locked, cases, budget))
                return False, reason
        return True, dict(examples=witnesses, projections=len(groups),
                          samples_truncated=len(groups) > len(witnesses))
    return oracle, None


def diagnose(model, catalog, budget, *, previous=None, limit=None):
    """Respect reconciliation history and preserve the options of deferred axes."""
    funcs, active, replaced, _ = validate(model, previous)
    _check_sources(model)
    keys(catalog, 'model_digest cost_basis mutable')
    require(catalog['model_digest'] == digest(model), '代价表与本次模型摘要不同，请重新审阅候选和依据')
    require(label(catalog['cost_basis']) and isinstance(catalog['mutable'], dict),
            '需要写明代价依据和明确可撤销的提议')
    costs = {}
    for k, spec in catalog['mutable'].items():
        keys(spec, 'cost say')
        require(k in active and active[k]['status'] == 'interpretation',
                '只能将当前有效的解释列为可撤销项，不能改写原话或使用暂缓、已替代的意见')
        require(label(spec['say']) and type(spec['cost']) is int and spec['cost'] > 0,
                '需要提议说明和正整数代价')
        costs[k] = spec['cost']
    require(limit is None or type(limit) is int and limit > 0, '方案数上限须为正整数')
    deferred = sorted(k for k, row in active.items() if row['status'] == 'defer')
    report = dict(model=model, catalog=catalog, previous=previous['seal'] if previous else None,
                  replaced=replaced, given=sorted(k for k, r in active.items() if r['status'] == 'given'),
                  locked=sorted(k for k, r in active.items()
                                if r['status'] == 'interpretation' and k not in costs),
                  deferred=deferred, held=sorted(set().union(*(names(active[k]['test']) for k in deferred))),
                  limit=limit, adopted=False, frozen=False)
    try:
        oracle, failure = _table(model, active, funcs, frozenset(costs), budget, report)
        if failure:
            return dict(report, status='conflict', conflict_reason=failure,
                        repairs=[], cores=[], calls=0, complete=True)
        return dict(report, **enumerate_corrections(costs, oracle, budget, limit=limit))
    except (Limit, TimeoutError, RecursionError) as exc:
        return dict(report, status='unknown', reason=str(exc) or '检查超出预算',
                    complete=False, repairs=[], cores=[], calls=0)


def page(report):
    status = report['status']
    head = {
        'consistent': '已列条件可以同时成立',
        'conflict': '仅撤掉允许修改的提议解决不了冲突',
        'repairs': '以下改法都能解除当前冲突',
        'partial': '只列出已经核实的部分改法',
        'unknown': '还不能判断有哪些可行改法',
    }
    lines = ['# ' + head[status], '']
    if not report['complete']:
        lines.extend([report['reason'] + '。未找到的方案仍可能存在。', ''])
    if status == 'conflict':
        reason = report['conflict_reason']
        if reason['kind'] == 'given_conflict':
            lines.append('以下已标为确定的规则互相矛盾。请核对原句、适用场景和版本。')
            ids = reason['given_core']
        else:
            lines.append('保留原话并维持暂缓项的选择范围时，以下解释挡住了所有改法。请先核实它们能否调整。')
            ids = reason['locked_core']
        for k in ids:
            row = next(r for r in report['model']['rules'] if r['id'] == k)
            quotes = '、'.join('“' + ref['quote'] + '”' for ref in row['basis'])
            lines.append(f'- {k} 引自 {quotes}')
    if report['cores']:
        defs = report['catalog']['mutable']
        scope = '保留固定条件和暂缓项的所有可选组合' if report['deferred'] else '保留固定条件'
        lines.append(scope + '时，以下各组提议不能同时满足。')
        for core in report['cores'][:3]:
            lines.append('- ' + '、'.join('“' + defs[k]['say'] + '”' for k in core['kept']))
        if len(report['cores']) > 3:
            lines.append('其余已核实的冲突见 corrections.json。')
        lines.append('')
    if report['repairs']:
        defs = report['catalog']['mutable']
        lines.extend([report['catalog']['cost_basis'], ''])
        for i, repair in enumerate(report['repairs'][:5], 1):
            items = '、'.join('“' + defs[k]['say'] + '”' for k in repair['drop'])
            lines.append(f"{i}. 不再要求{items}，合计代价 {repair['cost']}。")
        if len(report['repairs']) > 5:
            lines.append('其余已核实的方案见 corrections.json。')
        lines.extend(['', '放宽要求后，具体处理方式仍待决定。每组恢复其中任意一条都会再次冲突。代价由建模者提供。'])
    if report['deferred']:
        lines.extend(['', '暂缓的决定不在这里追问。修正需要保留原话允许的全部暂缓组合。'])
    lines.extend(['', '仅检查已列的真假条件。例子不代表实际选择。未改写任何规则，未批准或冻结。', ''])
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('model', type=Path)
    p.add_argument('--digest', action='store_true', help='只打印输入的规范化摘要')
    p.add_argument('--catalog', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--prev', type=Path, help='前轮 reconcile.py 输出目录')
    p.add_argument('--limit', type=int)
    p.add_argument('--ms', type=int, default=6000)
    p.add_argument('--work', type=int, default=1500000)
    args = p.parse_args()
    try:
        model = read(args.model)
        if args.digest:
            require(not (args.catalog or args.out or args.prev or args.limit is not None),
                    '只取摘要时请移除推演参数')
            print(digest(model))
            return 0
        require(args.catalog and args.out, '需要 --catalog 代价表和 --out 新目录')
        require(args.work > 0 and args.ms > 0, '预算必须是正数')
        prev = read(args.prev / 'review.json') if args.prev else None
        b = Budget(args.work, args.ms)
        r = diagnose(model, read(args.catalog), b, previous=prev, limit=args.limit)
        r['stats'] = b.stats()
        r['seal'] = digest(r)
        summary = page(r)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / 'corrections.json').write_text(
            json.dumps(r, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        (args.out / 'scene.md').write_text(summary, encoding='utf8')
        print(r['status'], len(r['repairs']), 'repairs', len(r['cores']), 'cores')
        return {'consistent': 0, 'repairs': 0, 'conflict': 1, 'partial': 3, 'unknown': 3}[r['status']]
    except (KeyError, TypeError, ValueError, OSError, AttributeError, IndexError, RecursionError) as exc:
        print('请核对依据、代价或输入格式', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
