"""Infer how much success history a single decision might need, then challenge it."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if __name__ == '__main__' and importlib.util.find_spec('z3') is None:
    py = Path.home() / '.codex/tools/spec-first-fsm/z3-5.5.0.0/Scripts/python.exe'
    if not py.exists() or py.resolve() == Path(sys.executable).resolve():
        sys.exit('需要安装 z3-solver 的 Python 环境')
    sys.exit(subprocess.call([str(py), '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(HERE))
import z3 as z
from contrast import read
from learn_rules import modules, potential
from memory_behavior import audit, canonical, distinguish, replay
from memory_evidence import histories, incompatible, missing_facts
from memory_fit import Checks, Fit
from memory_names import names
from premises import Budget, Limit
from spec_only import digest, require


def _least(m, h, visible, checks, bound, result):
    for k in range(h['separation']['lower'], bound + 1):
        fit = Fit(m, h, visible, k, checks)
        if checks.sat(fit.solver):
            return fit, fit.candidate()
        result['unsat_sizes'].append(k)
    return None, None


def _save(m, result, machine, b):
    verdict = audit(m, machine, b)
    image = canonical(m, machine, b)
    key = digest(image)
    result['behaviors'].setdefault(key, dict(machine=machine, check=verdict, visible=image))
    return key


def _question(m, entry, first, second, b, expected):
    pair = distinguish(m, entry[first]['machine'], entry[second]['machine'], b)
    require(pair is not None and len(pair['steps']) == expected, '求解器与重放得到的分歧长度不同')
    positive = pair['left'][-1]['allow']
    return dict(steps=pair['steps'], yes=first if positive else second, no=second if positive else first,
                accept=pair['left' if positive else 'right'], refuse=pair['right' if positive else 'left'])


def _enumerate(m, fit, result, limit):
    enum = result['enumeration']
    keys = set()
    while fit.checks.sat(fit.solver):
        if enum['assignments'] >= limit:
            raise Limit('记忆编码枚举达到上限，不能断言已列完所有行为')
        machine = fit.candidate()
        key = _save(m, result, machine, fit.b)
        keys.add(key)
        enum['assignments'] += 1
        fit.exclude(machine)
    require(keys == result['behaviors'].keys(), '独立分歧样例与完整枚举不一致')
    enum['complete'] = True


def _support(m, result, b):
    q = result['question']
    split = {'yes': [], 'no': []}
    for k, entry in result['behaviors'].items():
        trace = replay(m, entry['machine'], q['steps'], b)
        require(all(x['allow'] for x in trace[:-1]), '最短分歧的前缀不是共同可办理步骤')
        split['yes' if trace[-1]['allow'] else 'no'].append(k)
    require(all(split.values()), '分歧的两种结果均需证据')
    result['answer_groups'] = split


def _explain(m, result, b):
    q = result.get('question')
    order = ([q['yes'], q['no']] if q else []) + sorted(result['behaviors'])
    for key in dict.fromkeys(order):
        entry = result['behaviors'][key]
        entry['readings'] = names(m, entry['machine'], b, limit=3)
    if q and result.get('answer_groups'):
        # Prefer behaviorally verified short descriptions. The question
        # and its two actual outcomes must remain the same.
        for side, field in [('yes', 'accept'), ('no', 'refuse')]:
            pool = result['answer_groups'][side]
            def cost(key):
                examples = result['behaviors'][key]['readings']
                return min((len(x['say']) for x in examples), default=10**9), key

            best = min(pool, key=cost)
            if q[side] != best and result['behaviors'][best]['readings']:
                trace = replay(m, result['behaviors'][best]['machine'], q['steps'], b)
                require(trace[-1]['allow'] == (side == 'yes') and all(x['allow'] for x in trace[:-1]),
                        '中文解释与分歧不符')
                q[side], q[field] = best, trace


def solve(m, b, *, maximum=6, extra=0, depth=24, enumerate_limit=0, explain=True, updates=()):
    require(all(type(x) is int for x in (maximum, extra, depth, enumerate_limit)) and
            1 <= maximum <= 32 and 0 <= extra < maximum and depth > 0 and enumerate_limit >= 0,
            '需要 1 到 32 个记忆状态，额外状态数低于上限。深度须正，枚举上限不可为负')
    checks = Checks(b)
    result = dict(status='unknown', input=digest(m), adopted=False, frozen=False,
                  semantics='同一起点，硬前提和写入固定。成功时只按旧记忆和动作更新记忆。拒绝不改变事实和记忆。',
                  minimum=None, maximum=maximum, extra=extra, unsat_sizes=[], depth=depth, complete=False,
                  question=None, behaviors={}, frontier={},
                  enumeration=dict(limit=enumerate_limit, assignments=0, complete=False))
    try:
        h = result['history'] = histories(m, b, updates=updates)
        if h['update_fields']:
            names_before = '、'.join(_label(m, k, fact=True) for k in h['update_fields'])
            result['semantics'] = ('同一起点，硬前提和写入固定。成功时可以按旧记忆、动作及操作前的“'
                                   + names_before + '”更新记忆。拒绝不改变事实和记忆。')
        if h['issues'] or not h['observations']:
            result.update(status='revise', reason=(h['issues'][0]['reason'] if h['issues'] else
                          '没有明确历史触及待学习的决定。先核对硬前提和给定样例'))
            return result
        h['separation'] = incompatible(h, b)
        visible = potential(m, h['target'], b)
        fit, machine = _least(m, h, visible, checks, maximum, result)
        if not fit:
            result.update(status='larger', reason='当前记忆上限内没有一致解释。可扩大范围或核对材料')
            return result
        ref = result['reference'] = _save(m, result, machine, b)
        result['minimum'] = fit.k
        if extra:
            require(extra + fit.k <= maximum, '探查更大记忆超出本次上限，请调整 maximum')
            fit = Fit(m, h, visible, fit.k + extra, checks)
        result['examined_size'] = fit.k
        alt, length = fit.frontier(machine, depth, result['frontier'])
        if alt is not None:
            key = _save(m, result, alt, b)
            result['question'] = _question(m, result['behaviors'], ref, key, b, length)
        result.update(complete=True, status='ask' if alt is not None else 'same')
        if enumerate_limit:
            if alt is None:
                result['enumeration'].update(complete=True, by_equivalence=True)
            else:
                try:
                    _enumerate(m, fit, result, enumerate_limit)
                    _support(m, result, b)
                except (Limit, RecursionError) as e:
                    result['enumeration']['reason'] = str(e) or '未列完'
        if result['enumeration']['complete'] or alt is None:
            result['behavior_count'] = len(result['behaviors'])
        if explain:
            try:
                _explain(m, result, b)
            except (Limit, RecursionError) as e:
                result['names_unknown'] = str(e)
    except (Limit, RecursionError) as e:
        result.update(status='unknown', complete=False, reason=str(e) or '尚未完成')
    finally:
        h = result.get('history')
        if h and not h['issues'] and h['observations']:
            try:
                h['other_fields'] = missing_facts(m, h, b)
            except (Limit, RecursionError) as e:
                h['fields_unknown'] = str(e)
        result['proof'] = checks.stats()
    return result


def _label(m, k, *, fact=False):
    items = m['facts'] if fact else {a: v['text'] for a, v in m['actions'].items()}
    text = items[k]
    return text + (f'（{k}）' if list(items.values()).count(text) > 1 else '')


def _history(m, steps):
    phrases = []
    i = 0
    while i < len(steps):
        event = steps[i]
        j = i + 1
        while j < len(steps) and steps[j] == event:
            j += 1
        name = '“' + _label(m, event) + '”'
        phrases.append((f'连续 {j - i} 次' if j - i > 1 else '') + name)
        i = j
    return '，再'.join(phrases)


def page(m, r):
    if not r['complete']:
        return '# 先核对材料和推演范围\n\n' + r['reason'] + '。\n'
    q = r['question']
    if not q:
        return ('# 这组解释在当前范围内没有分歧\n\n记忆状态数最多为 ' + str(r['examined_size']) +
                '。更长的记忆、没有写下的行为和其他初始情况仍可能给出不同结果。尚未采纳。\n')
    action = _label(m, q['steps'][-1])
    lead = _history(m, q['steps'][:-1])
    start = '假设从同一个起点，先完成了' + lead + '。' if lead else '这次从原来的起点直接办理。'
    repeat = '再' if q['steps'][-1] in q['steps'][:-1] else ''
    return (start + '\n\n现在能不能' + repeat + action.rstrip('。？?') +
            '？\n\n一种做法是照常办，另一种是这次不办、保留已有结果。'
            '如果前面的经过本来就不可能，也请直接指出。\n')


def explanation(m, r):
    h = r.get('history')
    lines = ['# 哪些经过会改变结果', '', r['semantics'], '']
    if not h or h['issues']:
        return '\n'.join(lines + [r.get('reason', '材料待核实'), ''])
    if not r['complete']:
        lines += [r['reason'], '']
    if r['minimum'] is not None:
        size = r['minimum']
        lines.append(f'保留当前可用字段和写入，解释已知记录至少要区分 {size} 种记忆状态。' if size > 1
                     else '现有记录不要求额外记忆。')
    for item in h.get('separation', {}).get('witnesses', [])[:3]:
        a, b = (h['prefixes'][i] for i in item['nodes'])
        x, y = (h['observations'][i] for i in item['observations'])
        ending = _history(m, item['suffix'] + [h['target']])
        first = _history(m, a) or '从起点直接办理'
        second = _history(m, b) or '从起点直接办理'
        lines += ['', '- ' + first + '和' + second + '需要分开记。接下来同样尝试' + ending +
                  '，最终做决定时可用字段相同，结果却相反。相关原句为“' + x['quote'] + '”和“' + y['quote'] + '”。']
    options = h.get('other_fields', {}).get('minimum', [])
    if options and options[0]:
        lines += ['', '也可以先核实能否直接读取已有事实。仅为分开这些历史，增加“' +
                  '、'.join(_label(m, f, fact=True) for f in options[0]) + '”就够了。还要另查实际可见性。']
    if r['question']:
        lines += ['', '## 两种都能解释记录的做法', '']
        for side, name in [('yes', '这次能办'), ('no', '这次不能办')]:
            key = r['question'][side]
            names_found = r['behaviors'][key].get('readings', [])
            reading = names_found[0]['say'] if names_found else '未找到可靠的简短概括，见原始转移表。'
            lines.append('- ' + name + '。' + reading)
    if 'behavior_count' in r:
        lines += ['', f'在最多 {r["examined_size"]} 个记忆状态内，共有 {r["behavior_count"]} 种可区分行为。']
    elif r['complete']:
        lines += ['', '仅报告有证据的区别，未列完全部行为。']
    lines += ['', '样例之外的结果都只是候选。最省记忆不能说明当事人想要这种做法。']
    return '\n'.join(lines + [''])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('model', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--max-memory', type=int, default=6)
    ap.add_argument('--extra', type=int, default=0)
    ap.add_argument('--depth', type=int, default=24)
    ap.add_argument('--enumerate', type=int, default=0)
    ap.add_argument('--read-before', action='append', default=[])
    ap.add_argument('--work', type=int, default=600000)
    ap.add_argument('--ms', type=int, default=10000)
    args = ap.parse_args()
    try:
        m, b = read(args.model), Budget(args.work, args.ms)
        r = solve(m, b, maximum=args.max_memory, extra=args.extra, depth=args.depth,
                  enumerate_limit=args.enumerate, updates=args.read_before)
        r.update(z3=z.get_version_string(), format='memory-learn-1', stats=b.stats(),
                 modules=modules('memory_learn', 'memory_evidence', 'memory_fit',
                                 'memory_names', 'memory_behavior'))
        r['seal'] = digest(r)
        args.out.mkdir(exist_ok=False, parents=True)
        for name, obj in [('input', m), ('memory', r)]:
            (args.out / (name + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n',
                                                     encoding='utf8')
        (args.out / 'scene.md').write_text(page(m, r), encoding='utf8')
        (args.out / 'reason.md').write_text(explanation(m, r), encoding='utf8')
        print(r['status'], 'minimum', r['minimum'], 'behaviors', r.get('behavior_count', '?'), r['stats'])
        if r['complete'] and args.enumerate and not r['enumeration']['complete']:
            return 3
        return dict(same=0, ask=0, larger=1, revise=1, unknown=3)[r['status']]
    except (ValueError, OSError, AttributeError, TypeError, KeyError, IndexError, z.Z3Exception) as e:
        print('无法据此推演', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
