"""按 docs/research/discovery-plan.md 分阶段盲评。仅把 blind.json 交给评审。

prepare SOURCE BASE RESEARCH DIR    原话和两版首答各为一个数组，1 或 6 案。
seal DIR OPEN1 OPEN2                两位评审独立完成开放评分后封存。
  [{"id":"A","items":{"编号":{"score":2,"group":"语义组名","reason":"可省略"}}}]
score DIR PRE1 PRE2                 封存后才给评审预设，保持同一评审顺序。
  [{"id":"A","points":[{"编号":1},{"另一编号":0.5},{}]}]
  三点按命题顺序，首点代价高。逐点列出所有命中的编号，空对象表示明确遗漏。
summary DIR1 DIR2                   同序汇总两个六案组，逐位判断量化门槛。

使用新的目录，私存恢复表和封存文件。摘要便于核对，材料隔离和评审身份由主持人负责。
"""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import sys


SIDES = ('base', 'research')
FIELDS = ('scene', 'decision', 'left', 'right')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def string(value):
    return isinstance(value, str) and bool(value.strip())


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f'{path} 重复字段 {key}')
            result[key] = value
        return result
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def write(path, data):
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def index(rows, fields, label, ids=None):
    require(isinstance(rows, list) and len(rows) in (1, 6), f'{label} 须为 1 或 6 案的数组')
    result = {}
    for row in rows:
        require(isinstance(row, dict) and row.keys() == {'id', *fields}, f'{label} 案件字段不符')
        case = row['id']
        require(string(case) or type(case) is int, f'{label} 无效案号')
        require(case not in result, f'{label} 案号重复 {case}')
        result[case] = row
    require(ids is None or result.keys() == ids, f'{label} 案号缺漏或多余')
    return result


def prepare(source, base, research, directory):
    raw = [read(path) for path in (source, base, research)]
    cases = index(raw[0], ['text'], '原话')
    answers = {side: index(data, ['items', 'prompt', 'why', 'notes'], side, cases.keys())
               for side, data in zip(SIDES, raw[1:])}
    blind, mapping, used = [], [], set()
    for case, row in cases.items():
        require(string(row['text']), f'{case} 缺原话')
        items = []
        keys = {'id': case}
        for side in SIDES:
            answer = answers[side][case]
            label = f'{side}/{case}'
            require(all(string(answer[k]) for k in ('prompt', 'why', 'notes')), f'{label} 首答说明缺漏')
            require(isinstance(answer['items'], list) and 1 <= len(answer['items']) <= 6,
                    f'{label} 须有 1 至 6 项')
            keys[side] = []
            for rank, item in enumerate(answer['items'], 1):
                require(isinstance(item, dict) and item.keys() == set(FIELDS)
                        and all(string(x) for x in item.values()), f'{label}/{rank} 单项字段缺漏或多余')
                key = secrets.token_hex(4)
                while key in used:
                    key = secrets.token_hex(4)
                used.add(key)
                keys[side].append(key)
                items.append(dict(key=key, **{k: item[k].strip() for k in FIELDS}))
        secrets.SystemRandom().shuffle(items)
        blind.append(dict(id=case, text=row['text'], items=items))
        mapping.append(keys)
    key = dict(blind=digest(blind), cases=mapping,
               inputs={k: digest(data) for k, data in zip(('source', *SIDES), raw)})
    directory.mkdir(parents=True, exist_ok=True)
    require(not any(directory.iterdir()), '请使用空目录，保留已有材料')
    write(directory / 'key.json', key)
    write(directory / 'blind.json', blind)
    return dict(blind=key['blind'], key=digest(key))


def validate(blind, sheets, preset):
    require(isinstance(sheets, list) and len(sheets) == 2, '需要两份独立评分')
    field = 'points' if preset else 'items'
    judges = []
    for number, sheet in enumerate(sheets, 1):
        marks = index(sheet, [field], f'评审 {number}', {r['id'] for r in blind})
        for row in blind:
            case = row['id']
            label = f'评审 {number}/{case}'
            keys = {item['key'] for item in row['items']}
            value = marks[case][field]
            if preset:
                require(isinstance(value, list) and len(value) == 3, f'{label} 须明列三个预设点')
                for point, hits in enumerate(value, 1):
                    require(isinstance(hits, dict) and hits.keys() <= keys, f'{label}/{point} 无效预设编号')
                    require(all(type(v) in (float, int) and v in (.5, 1) for v in hits.values()),
                            f'{label}/{point} 命中分只接受 0.5 或 1')
            else:
                require(isinstance(value, dict) and value.keys() == keys, f'{label} 开放项编号缺漏或多余')
                for key, mark in value.items():
                    require(isinstance(mark, dict) and set(mark) in ({'group', 'score'}, {'group', 'score', 'reason'})
                            and string(mark['group']) and string(mark.get('reason', '-'))
                            and type(mark['score']) is int and 0 <= mark['score'] <= 3,
                            f'{label}/{key} 须有语义组及 0 至 3 整数评分')
        judges.append(marks)
    return judges


def stage(directory, blind, name, previous, paths):
    """只追加一次。读回时核对上一阶段的摘要，并再次检查评分的完整性。"""
    path = directory / (name + '.json')
    if paths:
        require(not paths[0].samefile(paths[1]), '两位评审不能共用同一文件')
        data = dict(previous=previous, sheets=[read(p) for p in paths])
    else:
        sealed = read(path)
        data = sealed['data']
        require(sealed['sha256'] == digest(data) and data['previous'] == previous, f'{name} 封存内容不符')
    judges = validate(blind, data['sheets'], name == 'preset')
    fingerprint = digest(data)
    if paths:
        write(path, dict(sha256=fingerprint, data=data))
    return judges, fingerprint


def materials(directory):
    blind = read(directory / 'blind.json')
    key = read(directory / 'key.json')
    require(digest(blind) == key['blind'], '匿名材料与恢复表不符')
    mapping = index(key['cases'], SIDES, '恢复表', {r['id'] for r in blind})
    for row in blind:
        sides = mapping[row['id']]
        require(all(isinstance(sides[s], list) and 1 <= len(sides[s]) <= 6 for s in SIDES)
                and sorted(sides['base'] + sides['research']) == sorted(i['key'] for i in row['items']),
                '恢复表编号缺漏或多余')
    return blind, mapping, digest(key)


def seal(directory, first, second):
    blind, _, previous = materials(directory)
    _, fingerprint = stage(directory, blind, 'open', previous, (first, second))
    return dict(open=fingerprint)


def compare(mapping, marks, points, limit):
    result, groups = {}, {}
    for side in SIDES:
        keys = mapping[side][:limit]
        groups[side] = {marks[k]['group'].strip() for k in keys if marks[k]['score'] >= 2}
        zeros = [k for k in keys if marks[k]['score'] == 0]
        best = [max(hits.get(k, 0) for k in keys) for hits in points]
        result[side] = dict(n=len(keys), useful=len(groups[side]), zero=len(zeros), zero_keys=zeros,
                            points=best, preset=sum(best), high_full=int(best[0] == 1))
    shared = groups['base'] & groups['research']
    for side in SIDES:
        only = groups[side] - shared
        result[side].update(only=len(only), only_groups=sorted(only))
    result.update(shared=len(shared), shared_groups=sorted(shared),
                  delta=len(groups['research']) - len(groups['base']))
    return result


def totals(cases):
    result = {}
    for scope in ('all', 'top3'):
        rows = [r[scope] for r in cases]
        summary = result[scope] = dict(shared=sum(r['shared'] for r in rows),
                                      delta=sum(r['delta'] for r in rows),
                                      wins=sum(r['delta'] > 0 for r in rows),
                                      ties=sum(r['delta'] == 0 for r in rows),
                                      losses=sum(r['delta'] < 0 for r in rows))
        for side in SIDES:
            counts = summary[side] = {k: sum(r[side][k] for r in rows)
                                      for k in ('n', 'useful', 'only', 'zero', 'preset', 'high_full')}
            counts['zero_pct'] = round(100 * counts['zero'] / counts['n'], 2)
    return result


def group(directory, paths=None):
    blind, mapping, previous = materials(directory)
    opens, frozen = stage(directory, blind, 'open', previous, None)
    presets, done = stage(directory, blind, 'preset', frozen, paths)
    judges = []
    for marks, points in zip(opens, presets):
        cases = []
        for case, lookup in mapping.items():
            args = lookup, marks[case]['items'], points[case]['points']
            cases.append(dict(id=case, all=compare(*args, 6), top3=compare(*args, 3)))
        judges.append(dict(cases=cases, total=totals(cases)))
    return dict(open=frozen, preset=done, judges=judges), [r['text'] for r in blind]


def checks(groups, total):
    a, b = total['base'], total['research']
    return dict(net_six=total['delta'] >= 6, both_positive=all(g['all']['delta'] > 0 for g in groups),
                more_wins=total['wins'] > total['losses'], preset=b['preset'] >= a['preset'] - 1,
                high_full=b['high_full'] >= a['high_full'] - 1,
                zero_rate=10 * b['zero'] <= b['n'], zero_count=b['zero'] <= a['zero'] + 1)


def summary(first, second):
    (a, left), (b, right) = group(first), group(second)
    require(len({''.join(text.split()) for text in left + right}) == 12, '须为两组六案，原话不得重复')
    judges = []
    for one, two in zip(a['judges'], b['judges']):
        groups = [one['total'], two['total']]
        total = totals(one['cases'] + two['cases'])
        gates = checks(groups, total['all'])
        judges.append(dict(groups=groups, total=total, checks=gates, quantitative_pass=all(gates.values())))
    return dict(judges=judges, quantitative_pass=all(j['quantitative_pass'] for j in judges),
                manual='须另核对展示问题是否违规，并单独记录业务负责人盲评。')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, inputs in [('prepare', ['source', 'base', 'research', 'dir']),
                         ('seal', ['dir', 'open1', 'open2']), ('score', ['dir', 'pre1', 'pre2']),
                         ('summary', ['dir1', 'dir2'])]:
        command = commands.add_parser(name)
        for field in inputs:
            command.add_argument(field, type=Path)
        if name in ('score', 'summary'):
            command.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.command == 'prepare':
        result = prepare(args.source, args.base, args.research, args.dir)
    elif args.command == 'seal':
        result = seal(args.dir, args.open1, args.open2)
    elif args.command == 'score':
        result, _ = group(args.dir, (args.pre1, args.pre2))
    else:
        result = summary(args.dir1, args.dir2)
    if getattr(args, 'out', None):
        write(args.out, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        sys.exit(str(error))
