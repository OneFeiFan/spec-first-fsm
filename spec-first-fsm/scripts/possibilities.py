"""Find candidate distinctions before committing to business rules."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analogies import propose
import evidence_gap
from contrast import read
from distinctions import derive, discriminate
from hypothesis_space import analyze
from inquiry import scan
from spec_only import keys, label, require, digest


def explore(data):
    keys(data, 'source', 'flows cases space scope evidence paths contrast crossing start competition')
    require(label(data['source']), '请保留完整原话')
    record = scan(data['source'], 'exercise')
    require('flows' not in data or isinstance(data['flows'], list), '动作对应需要数组')
    out = dict(source_hash=record['text_hash'], input_hash=digest(data), clauses=record['clauses'],
               analogies=propose(record, data.get('flows')), adopted=False, frozen=False)
    if out['analogies']['basis'] == 'hold':
        out['status'] = 'review'
        return out
    gap = (evidence_gap.infer(data['source'], data['evidence']) if 'evidence' in data
           else evidence_gap.initial(record['clauses']))
    if gap:
        out['evidence'] = gap
    if 'competition' in data:
        from competing_rules import infer as competing
        out['competition'] = competing(data['source'], data['competition'])
    if 'start' in data:
        from first_record import infer as prerequisites
        out['start'] = prerequisites(data['source'], data['start'])
    if 'crossing' in data:
        from cross_check import infer as compare_signals
        out['crossing'] = compare_signals(data['source'], data['crossing'])
    if 'contrast' in data:
        from independent_results import separate
        out['contrast'] = separate(data['source'], data['contrast'])
    if 'paths' in data:
        from path_context import infer as path_report
        out['paths'] = path_report(data['source'], data['paths'])
    if 'scope' in data:
        from scope_witness import infer
        out['scope'] = infer(data['source'], data['scope'])
    for branch in ('cases', 'space'):
        if branch not in data:
            continue
        spec = data[branch]
        keys(spec, 'anchor rows' if branch == 'cases' else 'anchor worlds',
             'domains protected' if branch == 'cases' else 'observed confirmed requires')
        anchor = spec['anchor']
        require(label(anchor) and anchor in data['source'], '推想须指出原话依据')
        payload = {k: v for k, v in spec.items() if k != 'anchor'}
        if branch == 'cases':
            protected = payload.pop('protected', None)
            result = derive(payload)
            result['probe'] = discriminate(payload, result)
            if 'protected' in spec:
                from reconsider import challenge
                require(isinstance(protected, list), '逐项指出不能反转的现场，纯假设用空列表')
                result['counterproposal'] = challenge(payload, result, protected)
        else:
            result = analyze(**payload)
        out[branch] = dict(result, anchor=anchor, assumed=True)
    return out


def brief(out):
    lines = ['内部推想，尚未采纳。先核实每个现场确实可能出现。']
    analogies = out['analogies']
    if analogies['basis'] == 'hold':
        return '原话可能有暂缓事项。先核对范围和最新答复，本次不生成候选。'
    if analogies['basis'] == 'adjacent_hints':
        lines.append('相邻用词可能并无联系，请核实前一步交出的东西是不是后一步要用的。')
    for hit in analogies['suggested']:
        anchors = ' → '.join(n['quote'] for n in hit['actions'])
        a, b = hit['distinction']
        lines.append(f"「{anchors}」借用{hit['analogy']}的关系，分开「{a}」和「{b}」。{hit['experiment']}")
    if analogies['unmatched'] or not analogies['suggested']:
        lines.append('有动作没找到对应先例，仍须用两次实际办理的差异检查。')
    if 'evidence' in out:
        lines.append(out['evidence']['note'])
    if 'contrast' in out:
        lines.append(out['contrast']['note'])
    if 'paths' in out:
        lines.append(out['paths']['note'])
    if 'scope' in out:
        lines.append(out['scope']['note'])
    if 'cases' in out:
        case = out['cases']
        lines.append(case['note'])
        if case['collisions']:
            p = case['collisions'][0]
            lines.append(f"原记录「{p['record']}」相同，{p['pair']} 得到 {p['results']}。")
        for i, key in enumerate(case['extra_keys'][:6]):
            cols = [case['columns'][j] for j in key]
            terms = [c['read'][0] if 'read' in c else '与'.join(c['same'])+'是否相同' for c in cols]
            lines.append(f"K{i} 可以区分样例的依据为 " + '、'.join(terms))
        if len(case['extra_keys']) > 6:
            lines.append('这里只列前六种组合，完整结果见报告。')
        if 'counterproposal' in case:
            report = case['counterproposal']
            interview = report['interview']
            options = [x for x in report['checks'] if x['minimum'] is not None]
            if interview['ranked']:
                pick = interview['ranked'][0]
                focus = pick['question']
                lines.append(f"先核实现场 {focus} 的结果，候选包括 {pick['options']}。")
                options = [x for x in options if any(c['id'] == focus for alt in x['alternatives']
                                                    for c in alt['changes'])]
            elif interview['status'] == 'unknown':
                lines.append(interview['reason'])
            if options:
                weakest = min(options, key=lambda x:x['minimum'])
                col = case['columns'][weakest['drop']]
                name = col['read'][0] if 'read' in col else '与'.join(col['same'])+'是否相同'
                lines.append(f"在组合 {weakest['key']} 中不看「{name}」，至少要改 {weakest['minimum']} 条假想结果。")
                for alternative in weakest['alternatives']:
                    changes = alternative['changes']
                    change = changes[0]
                    tail = '' if len(changes) == 1 else f"等共 {len(changes)} 条，完整改动须一并考虑"
                    lines.append(f"假如 {change['id']} 从「{change['before']}」变成「{change['after']}」{tail}。")
                lines.append('先核对这些变化是否违背原话，再比较谁会受影响。改动少不代表处理更好。')
            elif report['checks']:
                pair = report['checks'][0]['conflicts'][0]['pair']
                lines.append(f"保留受保护结果时无法在原组合中省掉这些区别，例如现场 {pair}。")
            else:
                lines.append(report['note'])
        probe = case['probe']
        if probe['status'] == 'ask':
            q = probe['ranked'][0]
            scene = probe['scenes'][q['question']]
            lines.append(f"从 {scene['start']} 只换 {scene['change']}，不同解释得到 {q['options']}。"
                         '先查这个变化是否可行，再问结果。')
        else:
            lines.append('若保持全部样例结果不变，' + probe['reason'])
    if 'competition' in out:
        from competing_rules import describe as show_competition
        lines.extend(show_competition(out['competition']))
    if 'start' in out:
        from first_record import describe
        lines.extend(describe(out['start']))
    if 'crossing' in out:
        crossing = out['crossing']
        lines.append(crossing['reason'])
        if crossing.get('proposals'):
            first = crossing['proposals'][0]
            item = first['item']
            question = item['decision'].rstrip('？?。')
            lines.append(f"假如{item['scene']}，{question}？"
                         f"可比较「{item['left']}」与「{item['right']}」。先核实这个现场能发生。")
        if crossing.get('hidden'):
            held = crossing['hidden'][0]
            lines.append(f"另有一项排除依据需核实。「{'，'.join(held['facts'])}」"
                         f"因「{held['reason']}」未参与排序。")
    if 'space' in out:
        space = out['space']
        lines.append(space['reason'])
        if space['ranked']:
            pick = space['ranked'][0]
            lines.append(f"候选问题「{pick['question']}」，{pick['pair']} 在 {pick['differences']} 的后果不同。")
            if len(pick['changed']) > 1:
                lines.append('此对解释还有其他答复变化，不能认定某一项单独导致后果。')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='原话 txt，或含 source 的 json')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    data = (read(args.input) if args.input.suffix.lower() == '.json'
            else dict(source=args.input.read_text(encoding='utf-8-sig')))
    out = explore(data)
    if args.out:
        with args.out.open('x', encoding='utf-8') as dst:
            json.dump(out, dst, indent=2, ensure_ascii=False)
            dst.write('\n')
    print(brief(out))
    statuses = [out.get('space', {}).get('status'), out.get('cases', {}).get('probe', {}).get('status')]
    statuses.append(out.get('scope', {}).get('status'))
    statuses.append(out.get('crossing', {}).get('status'))
    statuses.append(out.get('cases', {}).get('counterproposal', {}).get('interview', {}).get('status'))
    return 3 if 'unknown' in statuses else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print('材料需核对', exc, file=sys.stderr)
        sys.exit(2)
