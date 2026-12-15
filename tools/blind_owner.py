"""Owner-only evaluation for a single sealed case. Keep source, notes and answers private."""
import argparse
import hashlib
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blind_discovery import SIDES, digest, materials, read, require, string, write


def pool(directory, before):
    """Do not show a reviewer the version, rank or notes collected before generation."""
    raw = before.read_bytes()
    require(raw.strip(), '请先保留负责人看到问题前的记录')
    blind, mapping, fingerprint = materials(directory)
    require(len(blind) == 1, '一次只处理一个实际需求')
    case = blind[0]
    top = {s: mapping[case['id']][s][:3] for s in SIDES}
    selected = set(top['base'] + top['research'])
    choices = [i for i in case['items'] if i['key'] in selected]
    public = dict(text=case['text'], items=choices)
    private = dict(top=top, before=hashlib.sha256(raw).hexdigest(), case=fingerprint, pool=digest(public))
    write(directory / 'owner-private.json', private)
    write(directory / 'owner-pool.json', public)


def pack(directory, groups):
    """The blinded editor merges decisions, no automatic judgment from wording."""
    public = read(directory / 'owner-pool.json')
    private = read(directory / 'owner-private.json')
    require(digest(public) == private['pool'], '匿名材料已变')
    rows = read(groups)
    require(isinstance(rows, list) and rows, '缺少归并记录')
    items, used = [], set()
    for g in rows:
        require(isinstance(g, dict) and g.keys() == {'keys','question','prior'}
                and string(g['question']) and isinstance(g['prior'], str)
                and isinstance(g['keys'], list) and g['keys'] and all(map(string, g['keys'])), '归并字段有误')
        for k in g['keys']:
            require(k not in used, '一个决定不能算两次')
            used.add(k)
        items.append(g)
    require(used == {i['key'] for i in public['items']}, '需覆盖全部候选且不得增添')
    require(len(set(g['question'].strip() for g in items)) == len(items), '问题重复')
    secrets.SystemRandom().shuffle(items)
    groups_by_id = {str(i): g for i, g in enumerate(items, 1)}
    ballot = {i:g['question'] for i,g in groups_by_id.items()}
    write(directory / 'owner-map.json', dict(groups=groups_by_id, ballot=digest(ballot), previous=digest(private)))
    write(directory / 'ballot.json', ballot)


def results(directory, ratings, before):
    link = read(directory / 'owner-map.json')
    private = read(directory / 'owner-private.json')
    ballot = read(directory / 'ballot.json')
    require(digest(ballot) == link['ballot'] and link['previous'] == digest(private)
            and private['before'] == hashlib.sha256(before.read_bytes()).hexdigest(),
            '事前记录、选项或来源表有变')
    rows = read(ratings)
    require(isinstance(rows, dict) and rows.keys() == ballot.keys() == link['groups'].keys(),
            '逐项等负责人亲自判断，未评完不能算总数')
    accepted = {s: [] for s in SIDES}
    excluded = []
    for k, answer in rows.items():
        require(isinstance(answer, dict) and answer.keys() == {'rating','change'}
                and type(answer['rating']) is int and 1 <= answer['rating'] <= 5
                and isinstance(answer['change'], str), '每项记录本人档位和设计变化')
        row = link['groups'][k]
        require(row['question'] == ballot[k], '问题在展示后被改动')
        if row['prior'].strip():
            excluded.append(k)
        elif answer['rating'] >= 4:
            require(string(answer['change']), '需要本人核实设计变化')
            for side in SIDES:
                if set(row['keys']) & set(private['top'][side]):
                    accepted[side].append(k)
    delta = len(accepted['research']) - len(accepted['base'])
    return dict(accepted=accepted, prior=excluded, delta=delta, passes=delta > 0, answers=digest(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, fields in [('pool',['before']), ('pack',['groups']), ('score',['ratings','before'])]:
        child = commands.add_parser(name)
        child.add_argument('directory', type=Path)
        for f in fields:
            child.add_argument(f, type=Path)
    args = parser.parse_args()
    if args.command == 'pool':
        pool(args.directory, args.before)
    elif args.command == 'pack':
        pack(args.directory, args.groups)
    else:
        result = results(args.directory, args.ratings, args.before)
        write(args.directory / 'owner-result.json', result)
        print('负责人确认的高价值决定净增', result['delta'])


if __name__ == '__main__':
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError) as error:
        sys.exit(str(error))
