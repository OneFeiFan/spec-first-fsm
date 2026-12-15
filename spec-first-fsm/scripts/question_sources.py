"""Build a finite-to-finite interview. Keep missing facts and policy decisions separate."""
from collections import defaultdict, deque
from itertools import product
from math import prod
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from attribute_explore import holds
from learn_rules import permitted, replay
from premises import Limit, after
from reply_review import normalize
from spec_only import digest, keys, label, require


def bit(v):
    require(type(v) is bool, '尚不能判断的场景不可猜测答案')
    return 'yes' if v else 'no'


def _ids(items):
    require(isinstance(items, list) and all(map(label, items)) and len(set(items)) == len(items),
            '范围应为无重复的编号列表')
    return set(items)


def _catalog(m, r, b):
    scenes = {'policy': dict(kind='policy', passage=m['case']['quote'],
                             ask=m['ask']['question'], yes=m['ask']['yes'], no=m['ask']['no'])}
    rows = r['contexts']
    for f, (yes, no) in m['attributes'].items():
        b.check(len(r['case']['rows']) + 1)
        values = {f in rows[i] for i in r['case']['rows']}
        if len(values) == 2:
            scenes['fact:' + f] = dict(kind='fact', passage=m['case']['quote'],
                                       field=f, yes=yes, no=no)
    for rec in m['records']:
        for f in r['records'][rec['id']]['unknown']:
            key = 'record:' + rec['id'] + ':' + f
            require(key not in scenes, '记录字段编号冲突')
            yes, no = m['attributes'][f]
            scenes[key] = dict(kind='record', passage=rec['quote'], record=rec['id'],
                               field=f, yes=yes, no=no)
    return scenes


def _attributes(m, r, b, consult, parked, omit, capacity):
    """Use actual joint fillings of each past record, never products of its marginal bits."""
    require(r['case']['kind'] != 'impossible', '场景被排除，请先核实排除条件')
    rows, worlds = r['contexts'], r['worlds']
    options = r['case']['rows']
    require(options and options == [i for i, row in enumerate(rows) if holds(row, m['case']['known'])],
            '场景与原始事实不符')
    scenes = _catalog(m, r, b)
    past = {k for k, v in scenes.items() if v['kind'] == 'record'}
    require(consult <= past and not consult & omit, '只能主动查阅当前允许的旧记录字段')
    active = (scenes.keys() - past - omit) | consult | parked
    require(active <= scenes.keys(), '暂缓事项不在当前记录内，需处理旧问题的去向')
    wordings = set()
    for key in active:
        item = scenes[key]
        pair = frozenset(normalize(item[k]) for k in ('yes', 'no'))
        wording = item['kind'], normalize(item['passage']), pair
        require(len(pair) == 2 and all(pair) and wording not in wordings,
                '同一情境的问法无法区分，请在属性说明里写明对象，旧记录须有不同原话定位')
        wordings.add(wording)
    used = defaultdict(list)
    for q in sorted(past & active):
        used[scenes[q]['record']].append((q, scenes[q]['field']))
    records = {v['id']: v for v in m['records']}
    origins, outcomes = {}, {}
    questions = {q: dict(replies={}) for q in sorted(active)}
    for w in worlds:
        possibilities = []
        for k, fields in sorted(used.items()):
            example = records[k]
            b.check(1 + len(rows) * (len(fields) + len(example['known']) + 1))
            choices = {tuple((q, bit(f in row)) for q, f in fields)
                       for i, row in enumerate(rows) if holds(row, example['known'])
                       and w['decisions'][i] == example['outcome']}
            require(choices, '旧记录与这项解释无法同时成立')
            possibilities.append(sorted(choices))
        count = len(options) * prod(map(len, possibilities))
        if len(origins) + count > capacity:
            raise Limit('事实、政策和记录补全的联合情况超出预算，先缩小可查记录范围')
        b.check(count * (len(active) + 1))
        for combo in product(*possibilities):
            history = dict(pair for fill in combo for pair in fill)
            for i in options:
                case = rows[i]
                key = 'v' + str(len(origins))
                origins[key] = dict(behavior=w['id'], case=i, historical=history)
                outcomes[key] = bit(w['decisions'][i])
                for q, row in questions.items():
                    if q == 'policy':
                        response = outcomes[key]
                    elif q in past:
                        response = history[q]
                    else:
                        response = bit(scenes[q]['field'] in case)
                    row['replies'][key] = [response]
    if 'policy' in questions:
        # Ask about the actual case only once, for each surviving rule, every
        # possible completion of this case gives the same answer.
        questions['policy']['one_per'] = {k: x['behavior'] for k, x in origins.items()}
    return dict(target='current_case', scenes=scenes, origins=origins,
                model=dict(worlds=outcomes, questions=questions))


def _traces(m, r, b, capacity):
    """Find shortest common prefixes for every relevant set of surviving behaviors.

    Dominance only removes a prefix if a path no longer than it reaches
    the same modeled facts under *at least* the same policies.
    """
    worlds, rows, action = r['worlds'], r['contexts'], r['target']
    if len(worlds) > capacity:
        raise Limit('候选数超过预算')
    index = {frozenset(row): i for i, row in enumerate(rows)}
    ids = frozenset(w['id'] for w in worlds)
    require(len(ids) == len(worlds) and len(index) == len(rows), '重复的候选或情境')
    b.check(len(worlds) * (len(rows) + 1))
    lookup = {w['id']: w['decisions'] for w in worlds}
    results = {k: ''.join('?' if value is None else '1' if value else '0' for value in values)
               for k, values in lookup.items()}
    queue, seen = deque(), defaultdict(list)
    scenes, questions = {}, {}

    def add(state, group, trail):
        b.check(len(group) * (len(seen[state]) + 1))
        if len(group) <= 1 or any(group <= previous for previous in seen[state]):
            return
        seen[state].append(group)
        queue.append((state, group, trail))

    add(frozenset(m['initial']), ids, [])
    while queue:
        state, group, trail = queue.popleft()
        b.check(1 + len(m['actions']) * (len(state) + len(trail)))
        for a, op in sorted(m['actions'].items()):
            if not permitted(op, state):
                continue
            success = group
            if a == action:
                i = index[state]
                b.check(len(group))
                require(all(lookup[k][i] is not None for k in group), '共同前缀与可达性冲突')
                success = frozenset(k for k in group if lookup[k][i])
                if success and success < group:
                    ident = 'allow:' + digest([action, sorted(state)])[:16]
                    if ident not in scenes:
                        b.check(len(ids))
                        scenes[ident] = dict(kind='permission', index=i, before=sorted(state), leads=[],
                                             action=action, yes='可以办理，按当前设想改变状态',
                                             no='不能办理，保留现在的情况')
                        # "outside" is never an available answer. It also
                        # protects the scope of a deferred question.
                        questions[ident] = dict(domains=[], replies={
                            k: ['outside' if lookup[k][i] is None else bit(lookup[k][i])]
                            for k in sorted(ids)})
                    scene = scenes[ident]
                    require(scene['index'] == i, '行动情境摘要冲突')
                    scene['leads'].append(dict(steps=trail + [action], worlds=sorted(group)))
                    questions[ident]['domains'].append(sorted(group))
            if len(success) > 1:
                add(after(op, state), success, trail + [a])
    if scenes:
        used={a for item in scenes.values() for lead in item['leads'] for a in lead['steps']}
        words=[m['actions'][a]['text'] for a in used]
        names={normalize(word).casefold() for word in words}
        require(len(names)==len(used) and all(names) and all(
            not any(c in text for c in '“”\r\n？?') for text in words),
            '两条经过必须让人看得出区别。请给相关动作不同的单行名称，不含问号和双引号')
    return dict(target='reachable_decisions', scenes=scenes, origins={k: dict(behavior=k) for k in sorted(ids)},
                model=dict(worlds=results, questions=questions))


def translate(m, r, b, *, terms=None, capacity=2048):
    """Only consume a fresh report or a version checked by scoped_rules.load_report."""
    memory = 'behaviors' in r
    balance = r.get('format') == 'balance-1'
    require((balance or memory or r['status'] == 'conditional') and r['input'] == digest(m) and
            r['adopted'] is False and r['frozen'] is False, '只比较同一输入上的条件解释')
    require(type(capacity) is int and capacity > 0, '组合上限须为正整数')
    if terms is None:
        terms = {}
    keys(terms, '', 'deferred omit consult costs cost_basis lookups' + (' deferred_traces' if memory else ''))
    parked, omit, consult = [_ids(terms.get(k, [])) for k in ('deferred', 'omit', 'consult')]
    if balance:
        import balance_rules
        require(not consult, '差额核对没有可查档案')
        work = balance_rules.translate(m,r,b,capacity)
    elif memory:
        from memory_questions import build
        require(not consult, '记忆学习没有旧记录补充表')
        work = build(m, r, b, capacity, parked, terms.get('deferred_traces', []))
    elif 'attributes' in m:
        work = _attributes(m, r, b, consult, parked, omit, capacity)
    else:
        require(not consult, '动作学习没有旧记录补充表')
        work = _traces(m, r, b, capacity)
    require(not parked & omit, '撤掉的题不能用于代替暂缓，暂缓应保留联动保护')
    require((omit | parked) <= work['scenes'].keys(), '暂缓或撤下的旧题找不到对应场景，请先处理其去向')
    table = work['model']
    table['questions'] = {q: v for q, v in table['questions'].items() if q not in omit}
    for q in parked:
        table['questions'][q]['deferred'] = True
    if 'lookups' in terms:
        cfg=terms['lookups']
        keys(cfg,'fallible failures basis')
        pool=_ids(cfg['fallible'])
        require(label(cfg['basis']) and type(cfg['failures']) is int and 0<=cfg['failures']<=len(pool)
                and pool and pool<=table['questions'].keys() and not pool & parked
                and all(work['scenes'][q]['kind'] in ('fact','record') for q in pool),
                '只给能实际查证的事实或旧记录登记缺档次数和依据，不含暂缓或已排除题')
        work['lookups']=dict(fallible=sorted(pool),failures=cfg['failures'],basis=cfg['basis'])
    if 'costs' in terms or 'cost_basis' in terms:
        costs = terms.get('costs')
        require(label(terms.get('cost_basis')) and isinstance(costs, dict) and
                costs.keys() == table['questions'].keys() and costs and
                all(type(n) is int and n > 0 for n in costs.values()),
                '统一列出所有在表题目的正整数代价、单位和依据')
        table['cost_basis'] = terms['cost_basis']
        for q in sorted(costs):
            table['questions'][q]['cost'] = costs[q]
    work['input'] = r['input']
    work['terms'] = terms
    work['adopted'] = work['frozen'] = False
    return work


def scene(m, r, work, remaining, q, b, *, deferred=()):
    """Produce one prompt plus two internal witnesses. Only use the selected q."""
    table, detail = work['model'], work['scenes'][q]
    current = set(remaining)
    row = table['questions'][q]
    require(current and current <= table['worlds'].keys() and not row.get('deferred') and
            ('domains' not in row or any(current <= set(g) for g in row['domains'])),
            '前提、剩余范围或暂缓状态不允许此问')
    b.check(1 + len(current))
    if 'one_per' in row:
        choices={}
        for w in current:
            value=row['replies'][w]
            require(choices.setdefault(row['one_per'][w],value)==value,
                    '同一规则下尚有两种结果，先核实事实')
    parked=sorted(set(deferred)|{k for k,v in table['questions'].items() if v.get('deferred')})
    if parked:
        require(q not in parked and set(parked)<=table['questions'].keys(),'当前问题已暂缓或无法找回原题')
        b.check(len(current)*(1+len(parked)))
        # All translated tables have deterministic answers in each world.
        # Each specific parked tuple must remain possible on either branch.
        retained=defaultdict(set)
        for w in current:
            values=tuple(tuple(table['questions'][k]['replies'][w]) for k in parked)
            retained[values].add(tuple(row['replies'][w]))
        require(all(options=={('yes',),('no',)} for options in retained.values()),
                '不能通过其他问题代定暂缓项')
    prompt = dict(id=q, kind=detail['kind'], yes=detail['yes'], no=detail['no'])
    witnesses = {}
    for answer in ['yes', 'no']:
        key = next((k for k in sorted(current) if row['replies'][k] == [answer]), None)
        require(key is not None, '在当前实际情况里找不到两种后果')
        witnesses[answer] = dict(world=key, **work['origins'][key])
    if work['target'] == 'balance':
        from balance_rules import describe
        describe(m,r,prompt,q,witnesses)
    elif work['target'] == 'memory_behavior':
        from memory_questions import describe
        describe(m, r, detail, prompt, witnesses, b)
    elif detail['kind'] == 'permission':
        steps = next(t['steps'] for t in detail['leads'] if current <= set(t['worlds']))
        b.check(len(steps) * (len(m['facts']) + 1) * 2 + len(r['worlds']))
        worlds = {w['id']: w for w in r['worlds']}
        for key, w in witnesses.items():
            trace = replay(m, detail['action'], worlds[w['behavior']]['rule'], steps)
            before = trace[-2]['after'] if len(trace) > 1 else sorted(m['initial'])
            require(all(v['allow'] for v in trace[:-1]) and before == detail['before']
                    and bit(trace[-1]['allow']) == key, '共同经过或最后一步的分歧无法重放')
            w['trace'] = trace
        require(witnesses['yes']['trace'][:-1] == witnesses['no']['trace'][:-1], '先前结果已经分开')
        lead = '，再'.join('“'+m['actions'][a]['text'].strip().rstrip('。')+'”' for a in steps[:-1])
        context = ('假如先' + lead + '。' if lead else '假如前面还没办过任何一步。')
        action = m['actions'][detail['action']]
        do = action['text'].rstrip('。？?')
        repeat = '再' if detail['action'] in steps[:-1] else ''
        prompt.update(steps=steps, situation=context, ask='这时还能不能' + repeat + do + '？'
                      if repeat else '这时能不能' + do + '？',
                      yes='可以，' + repeat + do, no='这次不办，已有结果保持不变')
    else:
        quote = detail['passage'].strip().rstrip('。？?！!')
        if detail['kind'] == 'policy':
            prompt.update(situation='只看这一例。' + quote + '。', ask=detail['ask'])
        else:
            introduction = '请先查这条旧记录' if detail['kind'] == 'record' else '先核实本次情况'
            prompt.update(situation=introduction + '。“' + quote + '”。',
                          ask='当时是“' + detail['yes'] + '”还是“' + detail['no'] + '”？')
    return dict(prompt=prompt, witnesses=witnesses)


def page(s):
    p = s['prompt']
    lines = [p['situation'], '', p['ask']]
    if p['kind'] in ('policy', 'permission'):
        lines += ['', '1. ' + p['yes'], '2. ' + p['no'], '',
                  '如果经过有误、还有别的处理办法，或想先不决定，都可以直接说。']
    else:
        lines += ['', '查不到就留作未知。']
    return s.get('prefix', '') + '\n'.join(lines) + '\n'
