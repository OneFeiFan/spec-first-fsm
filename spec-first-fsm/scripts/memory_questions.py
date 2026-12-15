"""Translate a complete set of success-history behaviors into a finite interview."""
from collections import deque
from itertools import groupby

from learn_rules import modules, path_to, target_of
from memory_behavior import audit, canonical, replay
from premises import Limit
from reply_review import normalize
from spec_only import digest, require


LEARNER = ('memory_learn', 'memory_evidence', 'memory_fit', 'memory_names', 'memory_behavior')


def verify_source(m, r):
    require(r['format'] == 'memory-learn-1' and r['modules'] == modules(*LEARNER) and
            r['seal'] == digest({k: v for k, v in r.items() if k != 'seal'}) and
            r['input'] == digest(m), '记忆报告、输入或推演程序已变化，请按当前版本复核')


def _graphs(m, r, b, capacity):
    """Check every representative against the model and the observable graph it claims."""
    if {'format', 'modules', 'seal'} & r.keys():
        verify_source(m, r)
    if r['status'] == 'unknown':
        raise Limit('记忆学习尚未完成，不能规划后续问题')
    require(r['complete'] is True and r['status'] in ('ask', 'same'), '请先核对记忆学习材料和范围')
    entries, enum = r['behaviors'], r['enumeration']
    if r['status'] == 'ask' and (enum['complete'] is not True or 'reason' in enum):
        raise Limit('记忆行为尚未列全或分组未完成。原来的一问仍可用，不能据此规划后续问题')
    require(isinstance(entries, dict) and entries and r['reference'] in entries and
            type(r['behavior_count']) is int and r['behavior_count'] == len(entries),
            '记忆行为数量或参照行为不符')
    if len(entries) > capacity:
        raise Limit('可观察行为数超过预算')
    if r['status'] == 'same':
        require(len(entries) == 1 and r['question'] is None, '等价结论与候选不符')
    else:
        require(len(entries) > 1 and type(enum['assignments']) is int and
                type(enum['limit']) is int and len(entries) <= enum['assignments'] <= enum['limit'],
                '完整枚举与候选数量不符')
    minimum, size = r['minimum'], r['examined_size']
    require(all(type(x) is int for x in (minimum, size, r['maximum'], r['extra'])) and
            1 <= minimum <= size == minimum + r['extra'] <= r['maximum'] <= 32,
            '记忆学习边界不符')
    target, history = target_of(m, b), r['history']
    require(target == history['target'] and history['observations'] and not history['issues'],
            '没有一致的明确观察')
    graphs = {}
    for key in sorted(entries):
        item = entries[key]
        machine = item['machine']
        require(machine['size'] == (minimum if key == r['reference'] else size) and
                machine['target'] == target and machine.get('update_fields', []) == history['update_fields'],
                '候选机器使用了不同的范围或更新字段')
        require(digest(audit(m, machine, b)) == digest(item['check']), '样例重放结果有变化')
        image = canonical(m, machine, b)
        require(digest(image) == key == digest(item['visible']), '行为编号、可观察图与机器不一致')
        graphs[key] = image['rows']
    return graphs


def _vector(m, r, ids, steps, b):
    """Resolve an exact trace to the reply vector, keeping failed prefixes outside."""
    require(isinstance(steps, list) and steps and steps[-1] == r['history']['target'],
            '请列出从起点到待定动作的完整经过')
    replies = []
    for k in ids:
        trace = replay(m, r['behaviors'][k]['machine'], steps, b)
        if not all(t['allow'] for t in trace[:-1]):
            replies.append('outside')
        else:
            replies.append('yes' if trace[-1]['allow'] else 'no')
    return tuple(replies)


def _catalog(m, graphs, target, b):
    """BFS the joint visible state. A failed success prefix stays outside forever."""
    ids = tuple(graphs)
    start = (0,) * len(ids)
    parents, queue = {start: None}, deque([start])
    scenes, questions, vectors = {}, {}, {}
    while queue:
        state = queue.popleft()
        for col, action in enumerate(sorted(m['actions'])):
            b.check(1 + len(ids))
            post = tuple(-1 if i < 0 or rows[i][col] is None else rows[i][col]
                         for i, rows in zip(state, graphs.values()))
            count = len(ids) - post.count(-1)
            if count > 1 and post not in parents:
                parents[post] = state, action
                queue.append(post)
            if not count or post.count(-1) == state.count(-1):
                continue
            require(action == target, '固定动作不能出现候选分歧')
            vector = tuple('outside' if i < 0 else 'no' if j < 0 else 'yes'
                           for i, j in zip(state, post))
            if vector in vectors:
                continue
            steps = path_to(state, parents) + [action]
            b.check(len(steps) + len(ids))
            q = f'history:{len(steps):08d}:' + digest(steps)[:16]
            require(q not in scenes, '经过的摘要冲突')
            vectors[vector] = q
            domain = [k for k, value in zip(ids, vector) if value != 'outside']
            questions[q] = dict(domains=[domain], replies={k: [v] for k, v in zip(ids, vector)})
            scenes[q] = dict(kind='permission', steps=steps, action=action,
                             yes='可以，' + ('再' if action in steps[:-1] else '') +
                                 m['actions'][action]['text'].strip().rstrip('。'),
                             no='这次不办，已有结果保持不变')
    return scenes, questions, vectors


def build(m, r, b, capacity, parked, traces):
    graphs = _graphs(m, r, b, capacity)
    if len(graphs) > 1:
        names = [op['text'] for op in m['actions'].values()]
        normalized = {normalize(name).casefold() for name in names}
        require(len(normalized) == len(names) and all(normalized) and
                not any(c in name for name in names for c in '？?\r\n“”'),
                '每个动作需有清楚、互不重名的单行名称，避免问号和引号')
        vector = _vector(m, r, graphs, r['question']['steps'], b)
        for side in ('yes', 'no'):
            group = sorted(k for k, value in zip(graphs, vector) if value == side)
            require(group == sorted(r['answer_groups'][side]) and r['question'][side] in group and
                    'outside' not in vector, '首问与完整枚举中的共同经过或结果分组不符')
    scenes, questions, vectors = _catalog(m, graphs, r['history']['target'], b)
    require(isinstance(traces, list), '暂缓经过须为列表')
    for steps in traces:
        vector = _vector(m, r, graphs, steps, b)
        require(vector in vectors, '暂缓经过无法对应当前分歧，须先核对去向')
        q = vectors[vector]
        parked.add(q)
        scenes[q].setdefault('deferred_traces', []).append(steps)
    return dict(target='memory_behavior', scenes=scenes, examined_size=r['examined_size'],
                update_fields=r['history']['update_fields'], origins={k: dict(behavior=k) for k in graphs},
                model=dict(worlds={k: k for k in graphs}, questions=questions))


def describe(m, r, detail, prompt, witnesses, b):
    """Keep private memory numbers out of both the comparison and the question."""
    steps = detail['steps']
    for answer, witness in witnesses.items():
        machine = r['behaviors'][witness['behavior']]['machine']
        trace = replay(m, machine, steps, b)
        require(all(x['allow'] for x in trace[:-1]) and trace[-1]['allow'] == (answer == 'yes'),
                '共同经过或最后一步的分歧无法重放')
        witness['trace'] = trace
    yes, no = (witnesses[k]['trace'] for k in ('yes', 'no'))
    require(all(x['after'] == y['after'] for x, y in zip(yes[:-1], no[:-1])), '此前可见事实已经不同')
    phrases = []
    for action, group in groupby(steps[:-1]):
        count = len(list(group))
        text = m['actions'][action]['text'].strip().rstrip('。')
        phrases.append((f'连续 {count} 次' if count > 1 else '') + '“' + text + '”')
    situation = ('假设从同一个起点，先完成了' + '，再完成了'.join(phrases) + '。'
                 if phrases else '假设从同一个起点直接办理。')
    action = m['actions'][steps[-1]]['text'].strip().rstrip('。')
    repeat = '再' if steps[-1] in steps[:-1] else ''
    prompt.update(steps=steps, situation=situation, ask='这时能不能' + repeat + action + '？')
