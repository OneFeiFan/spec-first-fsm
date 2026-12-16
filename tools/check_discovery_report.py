"""Check archived counts and display the separate first-question audit. No trials run."""
from pathlib import Path
import argparse
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blind_discovery import checks, read, require, totals
from blind_novelty import totals as added_totals


def verify(data):
    require(len(data['judges']) == 2 and len(data['materials']) == 2, '评审或分组缺项')
    require(data['prompt_count'] == 24, '首问核对不全')
    # Numeric folder 1 uses s11 ... s16 to disambiguate IDs from bare ranks.
    groups = [('s' + name) if name.isdecimal() else name for name in data['materials']]
    outcomes = []
    for judge in data['judges']:
        cases = judge['paired']
        require(len(cases) == len({c['id'] for c in cases}) == 12, '需要十二个独立编号')
        require(all(c['id'].startswith(groups[i//6]) for i,c in enumerate(cases)), '组序与材料不符')
        calibrated = 'open' in judge
        original = judge.get('open', judge)
        for case in cases:
            for scope,limit in [('all',6), ('top3',3)]:
                row = case[scope]
                for side in ('base','research'):
                    r = row[side]
                    require(1 <= r['n'] <= limit and 0 <= row['shared'] <= r['useful'] <= r['n']-r['zero']
                            and r['zero'] >= 0, '计数越界')
                    require(len(r['points']) == 3 and all(x in (0,.5,1) for x in r['points']), '预设点越界')
                    r.update(only=r['useful']-row['shared'], preset=sum(r['points']),
                             high_full=int(r['points'][0] == 1))
                    if calibrated:
                        added = case['novel'][scope]
                        require(0 <= added['shared'] <= row['shared'] and
                                0 <= added[side]['only'] <= r['only'] and
                                added[side]['new'] == added[side]['only'] + added['shared'],
                                '新增计数与开放评分不符')
                        added['delta'] = added['research']['new'] - added['base']['new']
                row['delta'] = row['research']['useful'] - row['base']['useful']
        require(totals(cases) == original['total'] and
                [totals(cases[:6]),totals(cases[6:])] == original['groups'], '开放分与逐案不符')
        raw = original['total']['all']
        if calibrated:
            new = [c['novel'] for c in cases]
            require(added_totals(new) == judge['total'] and
                    [added_totals(new[:6]),added_totals(new[6:])] == judge['groups'], '新增数与逐案不符')
            adjusted = {**raw, **{k:judge['total']['all'][k] for k in ('wins','losses','delta')}}
            gates = checks(judge['groups'], adjusted)
            gates.update(top3_positive=judge['total']['top3']['delta'] > 0, open_retained=raw['delta'] >= 0)
        else:
            gates = checks(judge['groups'], raw)
        require(gates == judge['checks'] and all(gates.values()) == judge['quantitative_pass'],
                '门槛记录不符')
        outcomes.append(all(gates.values()))
    return all(outcomes)


def audit_summary(data):
    """Summarize the existing independent review, without rejudging any question."""
    rows = data['prompt_violations']
    require(isinstance(rows, list), '需要首问违规记录，未发现时用空数组')
    cases = {c['id'] for c in data['judges'][0]['paired']}
    seen = set()
    for row in rows:
        key = row['version'], row['case']
        codes = row['violations']
        require(key[0] in ('base', 'research') and key[1] in cases and key not in seen
                and isinstance(codes, list) and codes
                and all(type(code) is int and 1 <= code <= 4 for code in codes),
                '首问违规记录的版本、编号或类别有误')
        seen.add(key)
    return '首问审阅记录中，原版和研究版分别有 {} 和 {} 个首问违规。'.format(
        *(sum(side == version for side, _ in seen) for version in ('base', 'research')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    try:
        data = read(args.report)
        passed = verify(data)
        audit = audit_summary(data)
        print('逐项汇总一致。两位评审的数字门槛' + ('都已达到。' if passed else '未全部达到。'))
        print(audit)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        sys.exit(str(exc))
