"""按 docs/research/discovery-calibration.md 扣除模拟负责人事前想到的规则。

先由主持人在试答前独立留存 PRIOR，隔离原话以外的材料。每组均为六案。
PRIOR   [{"id":"C1","known":["已知一","已知二","已知三","已知四"]}, ...]
MATCH   [{"id":"C1","matches":{"该评审的语义组名":1}}, ...]  无匹配用 {}。

blind_discovery.py seal 后，再把事前记录交给两位评审，保持评审顺序。
  blind_novelty.py seal DIR PRIOR MATCH1 MATCH2
之后才交预设点，用 blind_discovery.py score 完成两组，再汇总。
  blind_novelty.py summary DIR1 DIR2 [--out FILE]
"""
import argparse
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd


def opened(directory):
    blind, mapping, previous = bd.materials(directory)
    bd.require(len(blind) == 6, '校准评测每组须为六案')
    judges, fingerprint = bd.stage(directory, blind, 'open', previous, None)
    return blind, mapping, judges, fingerprint


def validate(prior, sheets, judges):
    ids = judges[0].keys()
    for case, row in bd.index(prior, ['known'], '事前记录', ids).items():
        rules = row['known']
        bd.require(isinstance(rules, list) and len(rules) == 4 and all(map(bd.string, rules))
                   and len({r.strip() for r in rules}) == 4, f'{case} 须有四条不同的事前记录')
    bd.require(isinstance(sheets, list) and len(sheets) == 2, '需要两份独立匹配记录')
    result = []
    for number, (sheet, judge) in enumerate(zip(sheets, judges), 1):
        rows = bd.index(sheet, ['matches'], f'评审 {number}', ids)
        for case, row in rows.items():
            groups = {item['group'].strip() for item in judge[case]['items'].values()}
            hits = row['matches']
            bd.require(isinstance(hits, dict) and hits.keys() <= groups,
                       f'评审 {number}/{case} 只能匹配本人在该案封存的语义组')
            bd.require(all(type(i) is int and 1 <= i <= 4 for i in hits.values()),
                       f'评审 {number}/{case} 事前记录编号须为 1 至 4 的整数')
        result.append(rows)
    return result


def seal(directory, prior, first, second):
    bd.require(not (directory / 'preset.json').exists(), '预设评分已封存，不能事后追加匹配')
    _, _, judges, previous = opened(directory)
    bd.require(not first.samefile(second), '两位评审不能共用同一文件')
    data = dict(previous=previous, prior=bd.read(prior), matches=[bd.read(first), bd.read(second)])
    validate(data['prior'], data['matches'], judges)
    fingerprint = bd.digest(data)
    bd.write(directory / 'novelty.json', dict(sha256=fingerprint, data=data))
    return dict(open=previous, prior=bd.digest(data['prior']), novelty=fingerprint)


def subtract(scored, known):
    """scored 已按原顺序截取、逐项判定 2 或 3 分、按版去重。保留原分。"""
    shared = len(set(scored['shared_groups']) - known)
    result = dict(shared=shared)
    for side in bd.SIDES:
        only = len(set(scored[side]['only_groups']) - known)
        result[side] = dict(new=shared + only, only=only)
    result['delta'] = result['research']['new'] - result['base']['new']
    return result


def group(directory, number):
    blind, mapping, judges, previous = opened(directory)
    sealed = bd.read(directory / 'novelty.json')
    data = sealed['data']
    bd.require(sealed['sha256'] == bd.digest(data) and data['previous'] == previous, '事前匹配封存内容不符')
    matches = validate(data['prior'], data['matches'], judges)
    presets, done = bd.stage(directory, blind, 'preset', previous, None)
    results = []
    for marks, hits, points in zip(judges, matches, presets):
        original, cases = [], []
        for case, lookup in mapping.items():
            args = lookup, marks[case]['items'], points[case]['points']
            raw = dict(all=bd.compare(*args, 6), top3=bd.compare(*args, 3))
            original.append(raw)
            known = set(hits[case]['matches'])
            cases.append(dict(group=number, id=case, all=subtract(raw['all'], known),
                              top3=subtract(raw['top3'], known)))
        results.append((original, cases))
    hashes = dict(open=previous, prior=bd.digest(data['prior']), novelty=sealed['sha256'], preset=done)
    return results, [r['text'] for r in blind], hashes


def totals(cases):
    result = {}
    for scope in ('all', 'top3'):
        rows = [case[scope] for case in cases]
        deltas = [row['delta'] for row in rows]
        stats = result[scope] = dict(shared=sum(row['shared'] for row in rows), delta=sum(deltas),
                                     wins=sum(d > 0 for d in deltas), ties=deltas.count(0),
                                     losses=sum(d < 0 for d in deltas))
        for side in bd.SIDES:
            stats[side] = {k: sum(row[side][k] for row in rows) for k in ('new', 'only')}
    return result


def summary(first, second):
    a, left, h1 = group(first, 1)
    b, right, h2 = group(second, 2)
    bd.require(len({''.join(t.split()) for t in left + right}) == 12, '须为两组六案，原话不得重复')
    judges = []
    for (raw1, one), (raw2, two) in zip(a, b):
        original = dict(groups=[bd.totals(raw1), bd.totals(raw2)], total=bd.totals(raw1 + raw2))
        groups, total = [totals(one), totals(two)], totals(one + two)
        # 仅净增和胜负改用扣除后的数值。预设、高代价和零分仍取原始计数。
        raw = original['total']['all']
        gates = bd.checks(groups, {**raw, **{k: total['all'][k] for k in ('delta', 'wins', 'losses')}})
        gates.update(top3_positive=total['top3']['delta'] > 0, open_retained=raw['delta'] >= 0)
        judges.append(dict(groups=groups, total=total, checks=gates, quantitative_pass=all(gates.values()),
                           open=original, cases=one + two))
    return dict(hashes=[h1, h2], judges=judges, quantitative_pass=all(j['quantitative_pass'] for j in judges),
                manual='须另核对展示问题是否违规，并单独记录本版业务负责人盲评。模拟记录不能替代本人判断。')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    freeze = commands.add_parser('seal')
    for field in ('dir', 'prior', 'match1', 'match2'):
        freeze.add_argument(field, type=Path)
    report = commands.add_parser('summary')
    report.add_argument('dir1', type=Path)
    report.add_argument('dir2', type=Path)
    report.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.command == 'seal':
        result = seal(args.dir, args.prior, args.match1, args.match2)
    else:
        result = summary(args.dir1, args.dir2)
        if args.out:
            bd.write(args.out, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        sys.exit(str(error))
