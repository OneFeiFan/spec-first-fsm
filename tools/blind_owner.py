"""Owner-only evaluation for a single sealed case. Keep source, notes and answers private."""
import argparse
import hashlib
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blind_discovery import SIDES, digest, materials, read, require, string, write


def snapshot(folder):
    """Fingerprint the actual expanded skill, independent of its local directory name."""
    require((folder / 'SKILL.md').is_file(), '需要已展开的技能目录')
    return digest({p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in folder.rglob('*') if p.is_file() and '__pycache__' not in p.parts})


def prerecord(source, before, base, research):
    require(isinstance(source, list) and len(source) == 1 and isinstance(source[0], dict)
            and source[0].keys() == {'id', 'text'} and string(source[0]['text']), '需要一条原话')
    require(before.read_text(encoding='utf-8-sig').strip(), '需要负责人亲自给出的事前记录')
    return dict(source=digest(source), before=hashlib.sha256(before.read_bytes()).hexdigest(),
                base=snapshot(base), research=snapshot(research))


def pool(directory, before, record=None):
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
    if record:
        path, base, research = record
        expected = read(path)
        actual = prerecord([dict(id=case['id'], text=case['text'])], before, base, research)
        require(actual == expected, '原话、事前记录或技能快照与试答前不符')
        private['record'] = digest(expected)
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
    link = dict(groups=groups_by_id, ballot=digest(ballot), previous=digest(private))
    write(directory / 'owner-map.json', link)
    write(directory / 'ballot.json', ballot)
    # The coordinator keeps this blank form before sending only ballot.json to the owner.
    write(directory / 'ratings-form.json', dict(receipt=digest(link),
          ratings={k: dict(rating=None, change='') for k in ballot}))


def results(directory, ratings, before):
    link = read(directory / 'owner-map.json')
    private = read(directory / 'owner-private.json')
    ballot = read(directory / 'ballot.json')
    require(digest(ballot) == link['ballot'] and link['previous'] == digest(private)
            and private['before'] == hashlib.sha256(before.read_bytes()).hexdigest(),
            '事前记录、选项或来源表有变')
    require(materials(directory)[2] == private['case'], '底稿或匿名编号已变')
    rows = read(ratings)
    if 'record' in private:
        require(isinstance(rows, dict) and rows.keys() == {'receipt', 'ratings'}
                and rows['receipt'] == digest(link), '归并记录已变或评分不属于本次问卷')
        rows = rows['ratings']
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
    report = dict(accepted=accepted, prior=excluded, delta=delta, passes=delta > 0, answers=digest(rows))
    if 'record' in private:
        report.update(record=private['record'], receipt=digest(link))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, fields in [('register', ['source', 'before', 'base', 'research']),
                         ('pool',['before']), ('pack',['groups']), ('score',['ratings','before'])]:
        child = commands.add_parser(name)
        child.add_argument('directory', type=Path)
        for f in fields:
            child.add_argument(f, type=Path)
        if name == 'pool':
            child.add_argument('--record', type=Path, nargs=3, metavar=('FILE', 'BASE', 'RESEARCH'),
                               required=True, help='试答前生成的记录及对应的两个技能目录')
    args = parser.parse_args()
    if args.command == 'register':
        record = prerecord(read(args.source), args.before, args.base, args.research)
        args.directory.mkdir(parents=True, exist_ok=True)
        write(args.directory / 'owner-before.json', record)
        print('事前记录摘要', digest(record))
    elif args.command == 'pool':
        pool(args.directory, args.before, args.record)
    elif args.command == 'pack':
        pack(args.directory, args.groups)
        print('问卷和归并记录摘要', read(args.directory / 'ratings-form.json')['receipt'])
    else:
        result = results(args.directory, args.ratings, args.before)
        write(args.directory / 'owner-result.json', result)
        print('负责人确认的高价值决定净增', result['delta'])


if __name__ == '__main__':
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError) as error:
        sys.exit(str(error))
