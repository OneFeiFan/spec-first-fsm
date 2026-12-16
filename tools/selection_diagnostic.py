"""Retrospective choice bound. Requires already scored answers and *both* reviewers.

Never use during trials or as a selector. This cannot propose real questions.
"""
from itertools import combinations
from pathlib import Path
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd
import blind_novelty as bn


def bound(directory):
    blind, mapping, judges, previous = bn.opened(directory)
    saved = bd.read(directory/'novelty.json')
    data = saved['data']
    bd.require(saved['sha256'] == bd.digest(data) and data['previous'] == previous, '开放评分与匹配不符')
    matches = bn.validate(data['prior'], data['matches'], judges)
    presets, _ = bd.stage(directory, blind, 'preset', previous, None)
    output = []
    for case, sides in mapping.items():
        panels = [(set(m[case]['matches']), j[case]['items'], p[case]['points'])
                  for m,j,p in zip(matches,judges,presets)]

        def measure(keys):
            values = []
            for known,marks,targets in panels:
                groups = {marks[k]['group'].strip() for k in keys if marks[k]['score'] >= 2}
                gold = [max(t.get(k,0) for k in keys) for t in targets]
                values.append((len(groups-known),len(groups),sum(gold),gold[0],
                               -sum(marks[k]['score'] == 0 for k in keys)))
            return values

        bd.require(all(len(sides[side]) == 6 for side in bd.SIDES), '此诊断仅用于两份清单都占满六个位置的情形')
        original = measure(sides['base'])
        merged = sides['base'] + sides['research']
        best = 0
        for chosen in combinations(merged, 6):
            pair = measure(chosen)
            gain = min(a[0]-b[0] for a,b in zip(pair,original))
            if gain > best and all(x >= y for a,b in zip(pair,original) for x,y in zip(a[1:],b[1:])):
                best = gain
        output.append(dict(id=case, extra=best))
    return dict(cases=output, total=sum(r['extra'] for r in output),
                note='知道评分和已知事项后的逐案选择上限，只用于诊断。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    print(json.dumps(bound(args.directory), ensure_ascii=False, indent=2))
