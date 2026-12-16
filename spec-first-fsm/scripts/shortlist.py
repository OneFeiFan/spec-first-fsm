"""合并内部决定清单，按指定顺序列出至多六项。只校验编号和说明是否齐全。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_only import keys, label, require, unique


BASE = tuple(f'B{i}' for i in range(1, 7))
NEW = tuple(f'N{i}' for i in range(1, 7))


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
        keys(swap, 'in familiar preserve difference', 'out')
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path, help='一份 JSON 计划或计划数组')
    parser.add_argument('--out', type=Path, help='写入新文件，省略时输出到标准输出')
    args = parser.parse_args()
    try:
        data = json.loads(args.plan.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
        result = json.dumps(merge(data), ensure_ascii=False, indent=2)
        if args.out:
            with args.out.open('x', encoding='utf-8') as dst:
                print(result, file=dst)
        else:
            print(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
