"""Inspect exact retention and forecast errors only AFTER the blind stages are sealed.

Each position is counted once, without semantic deduplication. These are NOT
additional trial scores. Single field edits count as removal plus addition.
"""
import argparse
from collections import Counter, defaultdict, deque
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd
import blind_novelty as novelty


def pairs(row, sides):
    fields = ('scene', 'decision', 'left', 'right')
    contents = {r['key']: tuple(r[k] for k in fields) for r in row['items']}
    original = defaultdict(deque)
    for k in sides['base']:
        original[contents[k]].append(k)
    shared, added = [], []
    for k in sides['research']:
        bucket = original[contents[k]]
        if bucket:
            shared.append((bucket.popleft(), k))
        else:
            added.append(k)
    return shared, [k for bucket in original.values() for k in bucket], added


def audit(directory):
    blind, mapping, judges, previous = novelty.opened(directory)
    seal = bd.read(directory / 'novelty.json')
    data = seal['data']
    bd.require(seal['sha256'] == bd.digest(data) and data['previous'] == previous, '事前匹配封存内容不符')
    matches = novelty.validate(data['prior'], data['matches'], judges)
    presets, _ = bd.stage(directory, blind, 'preset', previous, None)
    for marks, hits, preset in zip(judges, matches, presets):
        totals = Counter()
        for row in blind:
            case = row['id']
            shared, removed, added = pairs(row, mapping[case])
            items = marks[case]['items']
            known = set(hits[case]['matches'])
            points = preset[case]['points']
            totals['unchanged'] += len(shared)
            for a, b in shared:
                totals['different_group'] += items[a]['group'].strip() != items[b]['group'].strip()
                totals['different_value'] += (items[a]['score'] >= 2) != (items[b]['score'] >= 2)
                totals['different_target'] += any(p.get(a, 0) != p.get(b, 0) for p in points)
            for name, keys in [('removed', removed), ('added', added)]:
                totals[name] += len(keys)
                for k in keys:
                    seen = items[k]['group'].strip() in known
                    totals[name + '_known'] += seen
                    totals[name + '_useful_unseen'] += not seen and items[k]['score'] >= 2
                    totals[name + '_on_target'] += any(p.get(k, 0) > 0 for p in points)
        yield totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+', type=Path)
    args = parser.parse_args()
    reports = [Counter(), Counter()]
    for path in args.folders:
        for report, tally in zip(reports, audit(path)):
            report.update(tally)
    print(json.dumps(reports, indent=2))


if __name__ == '__main__':
    main()
