"""After all judgments, compare panel predictions with the held-out prior.

Pass matching pairs of grade directories and votes.json. No prompts, private
owner records, or individual decisions are printed. Only six-case studies.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blind_discovery as bd
import blind_novelty as nv
from review_diagnostic import pairs
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'spec-first-fsm/scripts'))
from spec_only import digest


def aggregate(folders):
    totals = [defaultdict(Counter) for _ in range(2)]
    used, readers = set(), None
    for directory, source in folders:
        blind, mapping, judges, previous = nv.opened(directory)
        bd.stage(directory, blind, 'preset', previous, None)
        seal = bd.read(directory / 'novelty.json')
        data = seal['data']
        bd.require(seal['sha256'] == bd.digest(data) and data['previous'] == previous, '事前记录封存不符')
        matches = nv.validate(data['prior'], data['matches'], judges)
        panel = bd.read(source)
        if readers is None:
            readers = panel['readers']
        bd.require(panel['readers'] == readers and type(readers) is int and readers >= 2,
                   '不能混合不同人数的独立预想')
        votes = {row['id']:row for row in panel['cases']}
        bd.require(not used.intersection(votes) and votes.keys() == mapping.keys()
                   and len(votes) == len(panel['cases']), '题号重复或不符')
        used.update(votes)
        for row in blind:
            case = row['id']
            lookup, group = mapping[case], votes[case]
            _, removed, _ = pairs(row, lookup)
            clean = {r['key']:{k:r[k] for k in bd.FIELDS} for r in row['items']}
            original = [clean[k] for k in lookup['base']]
            bd.require(digest(original) == group['draft_hash'],
                       '原稿逐项摘要不匹配，检查是否有首尾空白被剔除')
            for n, token in enumerate(lookup['base'], 1):
                key = f'B{n}'
                count = group['votes'][key]
                refs = group['evidence'][key]
                bd.require(type(count) is int and 0 <= count <= readers and len(refs) == count
                           and len({r['reader'] for r in refs}) == count,
                           '预想数量与依据不一致')
                for out, marks, hit in zip(totals, judges, matches):
                    label = marks[case]['items'][token]['group'].strip()
                    known = label in hit[case]['matches']
                    changed = token in removed
                    out[count].update(n=1, known=int(known), replaced=int(changed),
                                      correct=int(known and changed))
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', type=Path, nargs=2, metavar=('GRADES','VOTES'), required=True, action='append')
    args = parser.parse_args()
    try:
        print(json.dumps(aggregate(args.pair), sort_keys=True, indent=2))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
