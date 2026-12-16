"""Keep the concerns of a separate delivery walkthrough in the review.

This is an accounting constraint over declared mappings, not a semantic judge.
"""
from forecast_panel import indexed
from spec_only import digest, keys, label, require


def attach(plans, reports, notes, links, additions):
    sources, mapping, extra = map(indexed, (notes, links, additions))
    tasks = plans if isinstance(plans, list) else [plans]
    require(sources.keys() == mapping.keys() == extra.keys() == {p['id'] for p in tasks},
            '交付推演、原稿对应、新项对应和计划题号不一致')
    for plan, report in zip(tasks, reports if isinstance(plans, list) else [reports]):
        case = plan['id']
        keys(sources[case], 'id open')
        keys(mapping[case], 'id baseline')
        keys(extra[case], 'id added')
        concerns = sources[case]['open']
        require(isinstance(concerns, list) and concerns, f'{case} 缺少交付决定')
        for row in concerns:
            keys(row, 'scene decision left right')
            require(all(map(label, row.values())) and row['left'].strip() != row['right'].strip(),
                    '交付推演的场景与两种处置需明确')
        before = mapping[case]['baseline']
        added = extra[case]['added']
        for match, allowed in ((before, set(plan['base'])),
                               (added, {s['in'] for s in plan['swaps']})):
            require(isinstance(match, dict) and match.keys() <= allowed, '交付对应引用了未知项目')
            require(all(type(n) is int and 1 <= n <= len(concerns) for n in match.values())
                    and len(set(match.values())) == len(match), '交付编号越界或重复')
        after = {k:n for k,n in before.items() if k in plan['order']}
        require(not set(after.values()).intersection(added.values()), '不能用已有的交付决定重复补位')
        after.update(added)
        lost = sorted(set(before.values()) - set(after.values()))
        require(1 not in lost, f'{case} 唯一覆盖首要交付风险的原项不能移出')
        require(len(after) >= len(before), f'{case} 原有交付问题覆盖数减少，请恢复原项或补上遗漏')
        report['handoff'] = dict(source_hash=digest(sources[case]), before=before, after=after,
                                 deferred=[concerns[i-1] for i in lost],
                                 gaps=[row for i,row in enumerate(concerns,1) if i not in after.values()])
        report['review'].append('核实交付对应是否真能用同一个决定回答。总数相同也可能退后了关键问题。')
