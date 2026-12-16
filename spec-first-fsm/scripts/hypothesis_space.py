"""Compare finite business explanations without adopting any of them."""
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from itertools import combinations
from math import fsum, log2

from spec_only import label, require


def _labels(table):
    return isinstance(table, dict) and all(label(k) and label(v) for k, v in table.items())


def _validate(worlds, confirmed, requires, observed):
    require(isinstance(worlds, dict) and worlds and all(map(label, worlds)), '缺少有名称的候选解释')
    require(_labels(confirmed) and _labels(observed), '已确认回答或观察结果缺少标签')
    questions, scenes = defaultdict(set), set()
    for row in worlds.values():
        require(isinstance(row, dict) and _labels(row.get('answers')) and
                _labels(row.get('effects')) and row['effects'], '候选缺少回答表或可见后果')
        scenes = scenes or set(row['effects'])
        require(row['effects'].keys() == scenes, '候选没有覆盖相同的后果场景')
        for q, answer in row['answers'].items():
            questions[q].add(answer)
    require(observed.keys() <= scenes, '有观察场景未列入后果表')
    require(isinstance(requires, dict), '缺少前提表')
    for q, conditions in requires.items():
        require(q in questions and isinstance(conditions, dict), '前提表中的问题不完整')
        for parent, allowed in conditions.items():
            require(parent in questions and isinstance(allowed, list) and allowed and
                    all(map(label, allowed)) and set(allowed) <= questions[parent], '前提问题或允许回答不在表中')
    try:
        TopologicalSorter(requires).prepare()
    except CycleError:
        raise ValueError('问题的前提存在循环') from None
    return questions


def _gain(groups, q):
    # I(effect; answer) = H(answer) - H(answer | effect). Equal mass per
    # signature, split equally among its distinct possible answers to q.
    weights = defaultdict(list)
    sizes = []
    for rows in groups.values():
        options = {row[q] for row in rows}
        sizes.append(len(options))
        for answer in options:
            weights[answer].append(1 / len(options))
    n = len(groups)
    masses = [fsum(parts) for parts in weights.values()]
    bits = (fsum(m * log2(n / m) for m in masses) - fsum(map(log2, sizes))) / n
    return round(bits, 12), sorted(weights)


def _rank(worlds, active, signatures, questions):
    groups, profiles = defaultdict(list), {}
    for name in active:
        answers = worlds[name]['answers']
        groups[signatures[name]].append(answers)
        # Clones cannot improve a witness. Keep the first name for ties.
        profile = signatures[name], tuple(answers[q] for q in questions)
        profiles.setdefault(profile, name)
    ranking = {}
    for q in questions:
        bits, options = _gain(groups, q)
        if bits > 0:
            ranking[q] = dict(question=q, bits=bits, options=options)
    if not ranking:
        return []

    best = {}
    for a, b in combinations(profiles.values(), 2):
        if signatures[a] == signatures[b]:
            continue
        left, right = worlds[a], worlds[b]
        changed = [q for q in questions if left['answers'][q] != right['answers'][q]]
        differences = sorted(k for k, v in left['effects'].items() if right['effects'][k] != v)
        distance = len(changed), len(differences)
        for q in changed:
            if q in ranking and (q not in best or distance < best[q]):
                best[q] = distance
                ranking[q].update(pair=[a, b], changed=changed, differences=differences)
    return sorted(ranking.values(), key=lambda item: (-item['bits'], item['question']))


def analyze(worlds, confirmed=None, requires=None, observed=None):
    """Return a conditional ranking, or stop with a reason and no questions.

    Each named world maps questions to answer labels in answers and scenes to
    visible results in effects. confirmed and observed use those same keys.
    requires[q][parent] lists acceptable explicitly confirmed parent answers.
    A witness minimizes changed applicable answers, then changed scenes.
    """
    confirmed = {} if confirmed is None else confirmed
    observed = {} if observed is None else observed
    requires = {} if requires is None else requires
    result = dict(active=[], effects=0, ranked=[])
    try:
        questions = _validate(worlds, confirmed, requires, observed)
    except ValueError as exc:
        return dict(result, status='unknown', reason=str(exc))

    if any(answer not in questions.get(q, ()) for q, answer in confirmed.items()):
        return dict(result, status='revise', reason='回答超出候选表，请保留原话并补充解释')
    dependencies = [(p, allowed) for q in confirmed for p, allowed in requires.get(q, {}).items()]
    if any(p in confirmed and confirmed[p] not in allowed for p, allowed in dependencies):
        return dict(result, status='conflict', reason='已有回答与其前提冲突')
    if any(p not in confirmed for p, _ in dependencies):
        return dict(result, status='blocked', reason='已有回答的前提尚未确认')

    eligible = sorted(q for q in questions if all(confirmed.get(p) in allowed
                      for p, allowed in requires.get(q, {}).items()))
    signatures = {}
    for name in sorted(worlds):
        row = worlds[name]
        if not observed.items() <= row['effects'].items():
            continue
        if any(q in row['answers'] and row['answers'][q] != v for q, v in confirmed.items()):
            continue
        if any(q not in row['answers'] for q in eligible):
            return dict(result, status='unknown', reason='仍有解释缺少适用问题的回答')
        signatures[name] = tuple(sorted(row['effects'].items()))
    if not signatures:
        return dict(result, status='conflict', reason='没有解释能同时符合已见结果和已确认回答')
    result.update(active=list(signatures), effects=len(set(signatures.values())))
    if result['effects'] == 1:
        return dict(result, status='review', reason='剩余解释的可见后果相同，无需再问')
    pending = [q for q in eligible if q not in confirmed]
    ranked = _rank(worlds, result['active'], signatures, pending)
    if not ranked:
        return dict(result, status='blocked', reason='当前没有既满足前提又能区分后果的问题')
    return dict(result, status='ask', ranked=ranked, reason='按独特后果等权估算信息增益')
