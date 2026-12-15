"""Filter bounded call traces from a verified archive. Never run a build or project code."""
import argparse
from itertools import product
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle_inputs
import compare_calls
from contrast import sha
from spec_only import canonical, digest, keys, label, require, unique


def number(text):
    # JS observes -0 even when its JSON token has no decimal point. Reject
    # overflow to infinity and negative underflow to zero on this boundary too.
    value = float(text)
    require(math.isfinite(value) and not (value == 0 and text.startswith('-')),
            '调用证据含负零或非有限数')
    return value if any(c in text for c in '.eE') else int(text)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique,
                      parse_int=number, parse_float=number, parse_constant=number)


def sequence(value):
    require(isinstance(value, list) and all(map(label, value)), '操作序列必须是编号数组')
    return tuple(value)


def ordered(value):
    # Object key order inside a JS argument can be observed by a callee.
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def plan_digest(plan):
    return digest(ordered(plan))


def index(plan):
    keys(plan, 'protocol assertions environment independent')
    protocol, env = plan['protocol'], plan['environment']
    keys(env, 'runtime artifact build driver collector comparator oracle', 'entry')
    require(all(env.values()) and type(plan['independent']) is bool, '缺少隔离判断或运行环境')
    if 'entry' in env:
        name = env['entry']
        require(label(name) and not any(ch in name for ch in ('\\', ':', '\0'))
                and not name.startswith('/') and name == str(PurePosixPath(name))
                and name != '.' and '..' not in PurePosixPath(name).parts, '入口须为构建内的相对路径')
    cmds, depth = protocol['actions'], protocol['maxSteps']
    require(type(depth) is int and 0 <= depth <= 40 and isinstance(cmds, dict) and cmds
            and all(map(label, cmds)) and sum(len(cmds)**i for i in range(depth+1)) <= 25000,
            '序列不适合直接穷举')
    space = [seq for n in range(depth+1) for seq in product(cmds, repeat=n)]
    expected = plan['assertions']
    keys(expected, 'cases rules')
    cases = expected['cases']
    require(isinstance(cases, list), '预期须逐条列出')
    refs = {sequence(x['sequence']): x for x in cases}
    require(len(refs) == len(cases) and set(refs) == set(space), '预期重复或缺失')
    common = dict(environment=digest(env), rules=digest(expected['rules']),
                  protocol=digest(ordered({k:x for k,x in protocol.items() if k != 'actions'})))
    rows = {}
    for seq in space:
        ref = refs[seq]
        require(isinstance(ref['steps'], list) and [x['action'] for x in ref['steps']] == list(seq),
                '预期动作不一致')
        rows[seq] = dict(**common, commands=digest(ordered([[a,cmds[a]] for a in seq])), expected=digest(ref))
    return rows


def scalar(value):
    if isinstance(value, list):
        return all(map(scalar, value))
    return (value is None or type(value) in (bool, str) or type(value) is int and abs(value) < 2**53
            or value == {'type':'undefined'})


def call_rows(rows, field, observations, ignored):
    """Check the archive format before compare_calls can coerce strings to tuples."""
    require(isinstance(rows, list), '观察记录应为数组')
    result = {}
    for row in rows:
        keys(row, field+' initial steps')
        seq = sequence(row[field])
        initial, steps = row['initial'], row['steps']
        require(seq not in result and isinstance(initial, dict) and set(initial) == observations
                and all(map(scalar, initial.values())), '序列重复或初始观察不完整')
        require(isinstance(steps, list) and len(steps) == len(seq), '缺步骤或有额外步骤')
        for name, step in zip(seq, steps):
            fields = observations | {'action'} | (set() if name in ignored else {'return'})
            require(isinstance(step, dict) and set(step) == fields and step['action'] == name
                    and all(map(scalar, step.values())), '动作、回执或观察字段不完整')
        result[seq] = dict(initial=initial, steps=steps)
    require(() in result, '缺少零步序列')
    for seq, row in result.items():
        require(canonical(row['initial']) == canonical(result[()]['initial']), '各条序列的初态不同')
        if seq:
            require(seq[:-1] in result and canonical(row['steps'][:-1]) == canonical(result[seq[:-1]]['steps']),
                    '相同前缀的逐步观察不一致')
    return result


def call_plan(plan):
    """Adapt maxSteps/sequence to the depth/input convention of observe_calls."""
    p = plan['protocol'].copy()
    keys(p, 'export setup actions observations maxSteps', 'args')
    p['depth'] = p.pop('maxSteps')
    require(1 <= p['depth'] <= 16 and len(plan['assertions']['cases']) <= 4096,
            '超出连续调用观察范围')
    require(label(p['export']) and isinstance(p.get('args', []), list)
            and isinstance(p['setup'], list), '构造或准备条件不完整')
    for command in [*p['setup'], *p['actions'].values()]:
        keys(command, 'call args')
        require(label(command['call']) and command['call'] not in ('constructor','__proto__')
                and isinstance(command['args'], list), '调用命令无效')
    obs = p['observations']
    require(isinstance(obs, dict) and obs and all(map(label, [*obs, *obs.values()]))
            and not set(obs) & {'action','return','throw','__proto__'}, '缺少观察定义或使用保留字段')
    rules = plan['assertions']['rules']
    require(isinstance(rules, dict), '调用计划须列明回执范围')
    ignored = rules.get('ignored_returns', [])
    require(isinstance(ignored, list) and all(map(label, ignored)) and len(set(ignored)) == len(ignored)
            and set(ignored) <= set(p['actions']) and (not ignored or label(rules.get('ignore_basis'))),
            '须事先说明哪些回执不比较及依据')
    return p, call_rows(plan['assertions']['cases'], 'sequence', set(obs), ignored), ignored


def verify_archive(archive, root, prev, curr, receipt):
    """Replay the comparator on local evidence, without importing or running the subject."""
    archive, root = archive.resolve(), root.resolve()
    paths = [archive / name for name in ('plan.json','expected.json','actual.json','paths.json','comparison.json')]
    require(all(path.resolve().parent == archive for path in paths)
            and (root/'bundle.json').resolve().parent == root, '归档文件超出指定目录')
    protocol, expected, actual, static, comparison = paths
    prior, refs, ignored = call_plan(prev)
    call_plan(curr)
    sealed = read(comparison)
    require(sealed['seal'] == receipt['result'] == digest({k:v for k,v in sealed.items() if k != 'seal'}),
            '比较记录与回执摘要不符')
    plan, sample = read(protocol), read(actual)
    read(static)  # Apply the same numeric checks before invoking the original comparator.
    require(set(prior) == set(plan) and all(ordered(prior[k]) == ordered(plan[k]) for k in prior),
            '旧计划与调用协议不符')
    obs = set(prior['observations'])
    exp = call_rows(read(expected), 'input', obs, ignored)
    require(set(refs) == set(exp) and all(canonical(exp[s]) == canonical(refs[s]) for s in refs),
            '旧计划与独立预期不符')
    keys(sample, 'entry sha256 observer planHash runtime rows')
    runtime = sample['runtime']
    require(isinstance(runtime, list) and len(runtime) == 4 and all(map(label, runtime))
            and re.fullmatch('[0-9a-f]{64}', runtime[-1]), '缺少运行环境或程序摘要')
    # The driver always emits a return value, even when the oracle deliberately ignores it.
    observed = call_rows(sample['rows'], 'input', obs, ())
    require(set(observed) == set(refs), '运行序列与旧计划不一致')
    entry = Path(sample['entry'])
    require(entry.is_absolute() and entry.resolve().is_relative_to(root), '实际入口不在指定构建内')
    relative = entry.resolve().relative_to(root).as_posix()
    require(prev['environment']['entry'] == relative, '旧计划入口与实际采集路径不符')
    graph = bundle_inputs.capture(read(root/'bundle.json'), root, '')
    require(not any(row['issues'] for row in graph['files'].values()), '构建来源、依赖或文件字节不符')
    result = compare_calls.report(root, protocol, expected, actual, static, ignored)
    require(canonical(result) == canonical(sealed) and result['status'] == 'matched_within_observed_bound',
            '归档比较未全部通过或不能重现')
    identity = result['identity']
    env = prev['environment']
    bindings = dict(runtime=runtime, artifact=sample['sha256'], build=identity['graph'],
                    driver=sample['observer'], collector=identity['static'], comparator=identity['comparer'])
    require(label(env['oracle']) and all(canonical(env[k]) == canonical(v) for k,v in bindings.items()),
            '旧计划环境与归档证据不符')
    source = dict(comparison=sha(comparison), seal=result['seal'], identity=identity,
                  entry=relative, artifact=sample['sha256'], ignored_returns=ignored)
    evidence = {tuple(r['input']):dict(row=i, digest=digest(r)) for i,r in enumerate(sample['rows'])}
    return source, evidence


def impact(prev, curr, receipt, *, archive=None, root=None):
    a, b = index(prev), index(curr)
    keys(receipt, 'plan result passed')
    previous, current = plan_digest(prev), plan_digest(curr)
    missing_entry = any('entry' not in p['environment'] for p in (prev,curr))
    old_receipt = 'entry' not in prev['environment'] and receipt['plan'] == digest(prev)
    require((receipt['plan'] == previous or old_receipt) and label(receipt['result']) and isinstance(receipt['passed'], list),
            '验收与旧计划不匹配')
    passed = {sequence(s) for s in receipt['passed']}
    require(passed <= set(a) and len(passed) == len(receipt['passed']), '旧验收包含额外或重复记录')
    require((archive is None) == (root is None), '请同时指定归档和构建根目录')
    source, verified = None, {}
    if archive is not None and not missing_entry:
        source, verified = verify_archive(archive, root, prev, curr, receipt)
    keep, rerun = [], []
    for seq, key in b.items():
        why = []
        if not prev['independent'] or not curr['independent']:
            why.append('isolation')
        if seq not in verified or seq not in passed:
            why.append('unverified')
        if seq in a:
            why.extend(k for k, value in key.items() if value != a[seq][k])
        if why:
            rerun.append(dict(sequence=list(seq), because=why))
        else:
            keep.append(dict(sequence=list(seq), snapshot=digest(key), evidence=verified[seq]))
    out = dict(previous=previous, current=current, receipt=digest(receipt), missing_entry=missing_entry,
               prior=source['seal'] if source else None, archive=source, selector=sha(Path(__file__)),
               reuse=keep, run=rerun, retired=sorted(set(a)-set(b)),
               assumption='仅筛选所列观察。每条从相同初态开始，无跨条状态，不读取未用命令。来源、隔离、环境和图外依赖仍需独立核实。')
    out['seal'] = digest(out)
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ('previous','current','receipt'):
        ap.add_argument(k, type=Path)
    ap.add_argument('--archive', type=Path, help='保存调用协议、预期、观察、静态位置和比较报告的目录')
    ap.add_argument('--root', type=Path, help='含 bundle.json 与原路径文件的授权构建根目录')
    ap.add_argument('--out', required=True, type=Path)
    a = ap.parse_args()
    try:
        result = impact(read(a.previous), read(a.current), read(a.receipt), archive=a.archive, root=a.root)
        with a.out.open('x', encoding='utf8') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print('reuse', len(result['reuse']), 'run', len(result['run']))
    except (ValueError, KeyError, IndexError, TypeError, OSError, AttributeError, RecursionError) as exc:
        print('不能确定复用范围', exc, file=sys.stderr)
        sys.exit(2)
