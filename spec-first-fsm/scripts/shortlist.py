"""合并内部决定清单，按指定顺序列出至多六项。可选绑定原稿，照原文取出保留项。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_only import digest, keys, label, require, unique


BASE = tuple(f'B{i}' for i in range(1, 7))
NEW = tuple(f'N{i}' for i in range(1, 7))


def check_branches(table, name):
    """For each possible old answer, require two different candidate outcomes."""
    keys(table, 'left right')
    for side, effects in table.items():
        require(isinstance(effects, list) and len(effects) == 2 and all(map(label, effects)),
                f'{name} 在原题 {side} 下缺少一边后果，可能依赖原答复')
        require(effects[0].strip() != effects[1].strip(),
                f'{name} 在原题 {side} 下两边相同，不能替代原题')


def ensure_independent(data):
    for plan in data if isinstance(data, list) else [data]:
        for item in plan['swaps']:
            if item.get('out') is not None:
                require('under' in item, f"{plan['id']} 需记录原题两个答案下新题各自的后果")


def shortlist(plan):
    """Use an empty swaps list to keep the base. An absent or null out fills a vacancy."""
    keys(plan, 'id base locked swaps order')
    require(label(plan['id']), 'id 需要非空名称')
    base, locked = plan['base'], plan['locked']
    require(isinstance(base, list) and 1 <= len(base) <= 6 and all(k in BASE for k in base)
            and len(set(base)) == len(base), 'base 需列出 1 至 6 个不同的 B1 至 B6 编号')
    require(isinstance(locked, dict) and locked and locked.keys() <= set(base)
            and all(map(label, locked.values())), 'locked 至少锁定一个原项，每项都要写明理由')
    swaps = plan['swaps']
    require(isinstance(swaps, list), 'swaps 应为数组，没有安全替换时填 []')
    replaced, added = {}, {}
    for swap in swaps:
        keys(swap, 'in familiar preserve difference', 'out item anticipated under')
        old, new = swap.get('out'), swap['in']
        require(new in NEW and new not in added, 'in 只能使用尚未用过的 N1 至 N6 编号')
        for field in ('familiar', 'preserve', 'difference'):
            require(label(swap[field]), f'{new} 需要写明 {field}')
        if old is not None:
            require(old in base and old not in replaced, 'out 必须是尚未替换的原项')
            require(old not in locked, f'{old} 已锁定，不能替换')
            replaced[old] = new
        added[new] = dict(id=new, action='added', out=old, familiar=swap['familiar'],
                          preserve=swap['preserve'], difference=swap['difference'])

        if 'under' in swap:
            require(old is not None, '空位补题没有需要反转的原项')
            check_branches(swap['under'], new)
            added[new]['under'] = swap['under']

    final = (set(base) - replaced.keys()) | added.keys()
    require(len(final) <= 6, '清单至多六项，已无空位可补入')
    order = plan['order']
    require(isinstance(order, list) and all(map(label, order)) and len(order) == len(final)
            and set(order) == final, f'order 须恰好列出以下各项一次 {sorted(final)}')

    trace = []
    for item in base:
        if item in locked:
            trace.append(dict(id=item, action='locked', reason=locked[item]))
        elif item in replaced:
            trace.append(dict(id=item, action='replaced', by=replaced[item]))
        else:
            trace.append(dict(id=item, action='kept'))
    trace.extend(added.values())
    review = ['助手和人工仍需核对原话、锁定理由和优先顺序。']
    if added:
        review.append('原决定是否已覆盖新项？固定其他答复后，新项能否单独改变结果？')
    if replaced:
        review.append('所有替换都生效后，原项的关键后果是否仍有覆盖或能安全后置？无法确认就保留原项。')
    return dict(id=plan['id'], order=order, trace=trace, review=review)


def merge(data):
    if not isinstance(data, list):
        return shortlist(data)
    require(data, '至少需要一份计划')
    reports = []
    seen = set()
    for i, plan in enumerate(data, 1):
        try:
            report = shortlist(plan)
            require(report['id'] not in seen, f"重复的 id {report['id']}")
        except ValueError as exc:
            raise ValueError(f'第 {i} 案，{exc}') from exc
        seen.add(report['id'])
        reports.append(report)
    return reports


def render(plans, draft):
    """Project each original row verbatim. Adding a question never edits a kept one."""
    reports = merge(plans)
    multiple = isinstance(plans, list)
    require(multiple == isinstance(draft, list), '原稿与计划都应为单案或都为数组')
    sources = {}
    for row in draft if multiple else [draft]:
        keys(row, 'id items', 'prompt notes why')
        require(label(row['id']) and row['id'] not in sources, '原稿编号缺失或重复')
        sources[row['id']] = row['items']
    tasks = plans if multiple else [plans]
    require(sources.keys() == {plan['id'] for plan in tasks}, '计划与原稿须逐案对应')
    for plan, report in zip(tasks, reports if multiple else [reports]):
        items = sources[plan['id']]
        require(isinstance(items, list) and plan['base'] == list(BASE[:len(items)])
                and len(items) == len(plan['base']), '必须按原顺序完整列出所有原题编号')
        by_id = dict(zip(plan['base'], items))
        for change in plan['swaps']:
            require('item' in change, '绑定原稿时，新项必须有完整引用的场景与后果')
            by_id[change['in']] = change['item']
        for row in by_id.values():
            keys(row, 'scene decision left right')
            require(all(map(label, row.values())) and row['left'].strip() != row['right'].strip(),
                    '场景、决定和两种不同结果不可缺失')
        report['items'] = [by_id[k] for k in plan['order']]
        require(len({digest(row) for row in report['items']}) == len(report['items']), '有完全相同的决定重复占位')
        report['draft_hash'] = digest(items)
        report['first'] = dict(id=plan['order'][0], **report['items'][0])
    return reports


def audit_forecasts(plans, reports, forecasts):
    """Require a link for replaced questions without claiming the forecast is true."""
    many = isinstance(plans, list)
    require(many == isinstance(forecasts, list), '事前预测与清单数量不一致')
    by_id = {}
    for case in forecasts if many else [forecasts]:
        keys(case, 'id anticipated')
        name, terms = case['id'], case['anticipated']
        require(label(name) and name not in by_id and isinstance(terms, list)
                and all(map(label, terms)) and len(set(s.strip() for s in terms)) == len(terms),
                '每案事前预测应有编号和独立短句，无法预测时给空列表')
        by_id[name] = terms
    batch = plans if many else [plans]
    require(set(by_id) == {p['id'] for p in batch}, '预测编号与清单不一致')
    for plan, report in zip(batch, reports if many else [reports]):
        prior = by_id[plan['id']]
        evidence = {}
        for change in plan['swaps']:
            old = change.get('out')
            if old is None:
                continue
            if old in report.get('cosmetic', {}) and 'anticipated' not in change:
                continue
            n = change.get('anticipated')
            require(type(n) is int and 1 <= n <= len(prior),
                    f'{old} 须指向一条先前写下的预测，找不到就保留原问')
            evidence[old] = prior[n-1]
        report['anticipated'] = evidence
        report['forecast_hash'] = digest(prior)
        report['review'].append('预测不能代替本人反馈。逐项核对是否真是同一决定，检查预测记录的时间与来源。')


def protect(plans, reports, witness):
    """An earlier independent review may reserve original questions for delivery."""
    from forecast_panel import indexed
    sources = indexed(witness)
    tasks = plans if isinstance(plans, list) else [plans]
    require(sources.keys() == {p['id'] for p in tasks}, '独立保护记录与原稿的题号不一致')
    for plan, report in zip(tasks, reports if isinstance(plans, list) else [reports]):
        note = sources[plan['id']]
        keys(note, 'id locked later', 'cosmetic contingent')
        fixed, later = note['locked'], note['later']
        require(isinstance(fixed, dict) and fixed and all(map(label, fixed.values()))
                and isinstance(later, list) and all(map(label, later))
                and len(later) + len(fixed) == len(plan['base'])
                and set(fixed).union(later) == set(plan['base']), '每个原项必须标为保护或可以稍后核实')
        local = note.get('cosmetic', {})
        require(isinstance(local, dict) and local.keys() <= set(later) and all(map(label,local.values())),
                '只改变显示的项目须在可后置清单，且须指出不变的结果')
        conditional = note.get('contingent', {})
        require(isinstance(conditional, dict) and len(conditional) <= 1
                and conditional.keys() <= set(later) and conditional.keys().isdisjoint(local)
                and all(map(label, conditional.values())), '最多一项依赖额外结构，须可后置，不能同时是显示偏好')
        if 'contingent' in note:
            report['contingent'] = conditional
            report['opening_exempt'] = 'B1' in conditional or 'B1' in local
            report['review'].append('额外前提尚未核实，只影响提问顺序，不能代替对原题的独立预想。')
        if local:
            report['cosmetic'] = {k:v for k,v in local.items() if k not in plan['order']}
            report['review'].append('原项若会影响行动、数量、证据、交付或恢复，不能依据显示偏好退后。')
        missing = set(fixed) - set(plan['order'])
        require(not missing, f"{plan['id']} 这些独立保护的原项必须保留原文 {sorted(missing)}")
        report['protected'] = dict(source=digest(note), locked=fixed,
                                   deferred=[b for b in later if b not in plan['order']])
        report['review'].append('保护意见仅是独立判断，仍需核实其他未列为首要的问题是否也有独立价值。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path, help='一份 JSON 计划或计划数组')
    parser.add_argument('--independent', action='store_true', help='替换时核对新决定在原题两种答复下都能成立')
    parser.add_argument('--forecast', type=Path, help='将每个退后项对应到看原稿前独立写下的预测')
    parser.add_argument('--protect', type=Path, help='不得移出独立交付判断明确保护的原题')
    parser.add_argument('--handoff', nargs=3, metavar=('NOTES', 'BASE', 'NEW'), type=Path,
                        help='按独立交付推演检查首要风险和覆盖数，输入清单、底稿对应、新增对应')
    parser.add_argument('--majority', action='store_true', help='只将过半预想明确命中的原题后置')
    parser.add_argument('--votes', type=Path, help='可选，对照多份独立预想的原始理由')
    parser.add_argument('--draft', type=Path, help='绑定原稿，按计划直接组装最终清单')
    parser.add_argument('--out', type=Path, help='写入新文件，省略时输出到标准输出')
    args = parser.parse_args()
    try:
        data = json.loads(args.plan.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
        if args.draft:
            draft = json.loads(args.draft.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
            report = render(data, draft)
        else:
            report = merge(data)
        if args.independent:
            require(args.draft, '使用 --independent 请同时提供 --draft')
            ensure_independent(data)
        if args.protect:
            require(args.draft, '使用 --protect 请同时提供 --draft')
            protect(data, report, json.loads(args.protect.read_text(encoding='utf-8-sig'),
                                             object_pairs_hook=unique))
        with_link = any('anticipated' in s for p in (data if isinstance(data, list) else [data])
                        for s in p['swaps'])
        require(not with_link or args.forecast, '计划包含事前预测编号，请传入 --forecast')
        if args.forecast:
            guesses = json.loads(args.forecast.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
            audit_forecasts(data, report, guesses)
        require(not args.majority or args.votes, '--majority 需要多份独立预想，请提供 --votes')
        if args.votes:
            from forecast_panel import attach
            require(args.forecast and args.draft, '使用 --votes 时请同时提供 --forecast 和 --draft')
            panel = json.loads(args.votes.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
            attach(data, report, panel)
            if args.majority:
                for row in report if isinstance(report, list) else [report]:
                    for old, refs in row['predictions'].items():
                        require(2 * len(refs) > panel['readers'],
                                f"{row['id']} 的 {old} 未获过半独立预想支持，请保留原问")
                    changed = {r['id'] for r in row['trace'] if r['action'] == 'replaced'}
                    require(changed <= row['predictions'].keys(),
                            '--majority 同样适用于显示项和特殊假设，不接受无预测的后置')
        if args.handoff:
            from handoff_coverage import attach as check_delivery
            require(args.draft, '使用 --handoff 请同时提供 --draft')
            check_delivery(data, report, *(json.loads(path.read_text(encoding='utf-8-sig'),
                                                       object_pairs_hook=unique) for path in args.handoff))
        result = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            with args.out.open('x', encoding='utf-8') as dst:
                print(result, file=dst)
        else:
            print(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
