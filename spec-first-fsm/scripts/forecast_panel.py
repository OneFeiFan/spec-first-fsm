"""Aggregate independent guesses about ordinary workflow. No access to actual owner priors.

Supply ordinary draft(s) and >=2 independent panel files. Each panelist:
1. Save concrete first impressions without seeing the draft.
2. Compare only their pre-written commitments to the draft, preserving reasons.
Matching is a semantic judgment. This tool checks references and counts votes.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_only import keys, require, label, digest, unique


def indexed(data):
    rows = data if isinstance(data, list) else [data]
    index = {}
    for row in rows:
        require(isinstance(row, dict) and label(row.get('id')) and row['id'] not in index,
                '每案需有唯一的非空 id')
        index[row['id']] = row
    require(index, '不能给空清单')
    return index


def aggregate(draft, files):
    cases = indexed(draft)
    require(len(files) >= 2, '至少需要两份独立预测')
    identities = set()
    bundles = []
    for before, links in files:
        forecasts, maps = indexed(before), indexed(links)
        require(cases.keys() == forecasts.keys() == maps.keys(), '原稿、预测和对照的题号应一致')
        fingerprint = digest(forecasts)
        require(fingerprint not in identities, '重复的预测文件不能算成两份独立意见')
        identities.add(fingerprint)
        bundles.append((forecasts, maps))
    report, printable = [], []
    for case, source in cases.items():
        items = source.get('items')
        require(isinstance(items, list) and 1 <= len(items) <= 6, '底稿需有一至六个原项')
        evidence = {f'B{i+1}': [] for i in range(len(items))}
        for j, (forecasts, maps) in enumerate(bundles, 1):
            keys(forecasts[case], 'id anticipated')
            predictions = forecasts[case]['anticipated']
            require(isinstance(predictions, list) and all(map(label, predictions))
                    and len({p.strip() for p in predictions}) == len(predictions),
                    '预测需为独立的具体说法')
            keys(maps[case], 'id matches')
            links = maps[case]['matches']
            require(isinstance(links, dict) and links.keys() <= evidence.keys(), '匹配的原项不在底稿中')
            seen = set()
            for base, ref in links.items():
                require(isinstance(ref, list) and len(ref) == 2 and label(ref[1]), '需逐项给出预测行号和理由')
                k, why = ref
                require(type(k) is int and 1 <= k <= len(predictions) and k not in seen,
                        '预测编号越界或重复，一条预测最多支持一项')
                seen.add(k)
                evidence[base].append(dict(reader=j, line=k, predicted=predictions[k-1], reason=why))
        # No smoothing, probabilities or hidden labels. Strictly descriptive.
        tally = {key:len(rows) for key, rows in evidence.items()}
        chosen = sorted([b for b in tally if tally[b]], key=lambda b: (-tally[b], b))
        preferred = [b for b in chosen if tally[b] * 2 > len(bundles)]
        anticipated = [b + ' ' + ' / '.join(item['predicted'] for item in evidence[b]) for b in chosen]
        printable.append(dict(id=case, anticipated=anticipated))
        report.append(dict(id=case, draft_hash=digest(items), votes=tally, majority=preferred,
                           forecast_index={b:i for i,b in enumerate(chosen, 1)}, evidence=evidence))
    many = isinstance(draft, list)
    return (printable if many else printable[0],
            dict(readers=len(files), predictions=sorted(identities), cases=report,
                 caveat='意见可能来自同一模型。未提及不等于没想到，赞同数不能当作真实概率。'))


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft', type=Path)
    parser.add_argument('--reader', nargs=2, metavar=('BEFORE', 'LINKS'), action='append', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='新建输出目录')
    args = parser.parse_args()
    try:
        forecast, record = aggregate(load(args.draft), [(load(x), load(y)) for x, y in args.reader])
        args.out.mkdir()
        for name, data in [('forecast', forecast), ('votes', record)]:
            with (args.out / (name + '.json')).open('x', encoding='utf-8') as out:
                print(json.dumps(data, ensure_ascii=False, indent=2), file=out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
