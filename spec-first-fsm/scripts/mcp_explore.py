"""Bounded, deterministic thought experiments. No application or solver process."""
from collections import deque
from itertools import combinations
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

import distinctions
import hypothesis_space
from spec_only import require


# Never coerce or trim keys: two distinct state IDs must not silently merge.
Name = Annotated[str, StringConstraints(strict=True, pattern=r'^\S(?:[^\r\n]*\S)?$', max_length=48)]
Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=160)]
Quote = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2000, pattern=r'\S')]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Step(Input):
    source: Name
    action: Name
    target: Name
    result: Text


class Alternative(Input):
    assumption: Text
    changes: list[Step] = Field(min_length=1, max_length=128)


class Concept(Input):
    values: dict[Name, Name] = Field(min_length=1, max_length=16)
    source: Text
    availability: Literal['reported', 'unknown', 'unavailable'] = 'unknown'


def index(steps, records):
    table = {s: {} for s in records}
    for step in steps:
        require(step.source in records and step.target in records, '起点和终点必须都在 records 中')
        row = table[step.source]
        require(step.action not in row, '同一状态的同一动作只能写一次，分支请拆成动作或假设')
        row[step.action] = (step.target, step.result)
    return table


class Model(Input):
    requirement: Quote
    assumption: Text
    initial: Name
    records: dict[Name, Text] = Field(min_length=1, max_length=16)
    steps: list[Step] = Field(min_length=1, max_length=128)
    alternatives: dict[Name, Alternative] = Field(default_factory=dict, max_length=4)
    concepts: dict[Name, Concept] = Field(default_factory=dict, max_length=8)

    @model_validator(mode='after')
    def validate_graph(self):
        require(self.initial in self.records, 'initial 必须在 records 中')
        require('base' not in self.alternatives, 'base 是初始假设的保留名称')
        base = index(self.steps, self.records)
        actions = {s.action for s in self.steps}
        for alt in self.alternatives.values():
            index(alt.changes, self.records)
            actions.update(s.action for s in alt.changes)
            require(any(base[s.source].get(s.action) != (s.target, s.result)
                        for s in alt.changes), '没有改变任何转移，请保留旧版本')
        require(len(actions) <= 12, '最多 12 种动作，请缩小业务范围')
        for concept in self.concepts.values():
            require(concept.values.keys() == self.records.keys(), '概念需要给所有状态赋值，不能用缺项制造区别')
        return self

    def graph(self, name):
        graph = index(self.steps, self.records)
        if name != 'base':
            require(name in self.alternatives, '没有该假设，请核实版本与名称')
            for s in self.alternatives[name].changes:
                graph[s.source][s.action] = (s.target, s.result)
        return graph


def reachable(graph, initial):
    """One shortest path per reachable state, including the empty path."""
    paths = {initial: []}
    queue = deque([initial])
    while queue:
        s = queue.popleft()
        for a in sorted(graph[s]):
            t = graph[s][a][0]
            if t not in paths:
                paths[t] = paths[s] + [a]
                queue.append(t)
    return paths


def difference(left, right, start, *, full=False):
    """Explore synchronized inputs. Neither missing edge is an observable result."""
    queue = deque([(start, [])])
    seen = {start}
    witness = gap = None
    changes = gaps = 0
    while queue:
        (p, q), prefix = queue.popleft()
        a, b = left[p], right[q]
        for action in sorted(a.keys() | b.keys()):
            if action not in a or action not in b:
                gaps += 1
                if gap is None:
                    gap = dict(actions=prefix + [action], missing='left' if action not in a else 'right')
                continue
            (u, x), (v, y) = a[action], b[action]
            if x != y:
                changes += 1
                if witness is None:
                    witness = dict(actions=prefix + [action], before=[p, q], results=[x, y])
                    if not full:
                        return witness
            if (u, v) not in seen:
                seen.add((u, v))
                queue.append(((u, v), prefix + [action]))
    if not full:
        return None
    return dict(status='different' if witness else 'incomplete' if gaps else 'no_difference_on_listed_paths',
                witness=witness, reachable_pairs=len(seen), differing_edges=changes,
                one_sided_edges=gaps, first_gap=gap)


def impact(m, left, right):
    a, b = m.graph(left), m.graph(right)
    return dict(left=left, right=right, **difference(a, b, (m.initial, m.initial), full=True))


def counterexample(m, hypothesis, action, expected, record):
    graph = m.graph(hypothesis)
    matched = omitted = 0
    for state, path in reachable(graph, m.initial).items():
        if record is not None and m.records[state] != record:
            continue
        if action not in graph[state]:
            omitted += 1
            continue
        matched += 1
        result = graph[state][action][1]
        if result != expected:
            return dict(status='counterexample', state=state, record=m.records[state],
                        actions=path + [action], expected=expected, actual=result)
    return dict(status='incomplete' if omitted or not matched else 'holds_on_listed_paths',
                matching_edges=matched, unspecified=omitted)


def history_candidates(graph, initial, pairs):
    """A predicate must be well defined over ALL paths reaching each state."""
    actions = sorted({a for row in graph.values() for a in row})
    found = []
    for kind in ('ever', 'last'):
        for event in actions:
            values = {initial: False}
            queue = deque([initial])
            while queue:
                s = queue.popleft()
                ambiguous = False
                for a, (t, _) in graph[s].items():
                    bit = a == event or (kind == 'ever' and values[s])
                    if t in values:
                        if values[t] != bit:
                            ambiguous = True
                            break
                    else:
                        values[t] = bit
                        queue.append(t)
                if ambiguous:
                    break
            else:
                hits = sum(values[x] != values[y] for x, y in pairs)
                if hits:
                    found.append(dict(predicate=kind, action=event, separates=hits,
                                      true_states=sorted(s for s in values if values[s])))
    return sorted(found, key=lambda row: -row['separates'])[:3]


def keys_for(edges, names):
    if not edges:
        return []
    sets = distinctions._minimal_sets([frozenset(i for i, k in enumerate(names) if k in e)
                                      for e in edges])
    return [[names[i] for i in row] for row in sets]


def collisions(m, name):
    graph = m.graph(name)
    paths = reachable(graph, m.initial)
    pairs = sorted(((a, b) for a, b in combinations(paths, 2) if m.records[a] == m.records[b]),
                   key=lambda pair: sum(len(paths[s]) for s in pair))
    names = sorted(m.concepts)
    known = [k for k in names if m.concepts[k].availability == 'reported']
    edges, remaining = [], []
    example = None
    best = None
    for a, b in pairs:
        witness = difference(graph, graph, (a, b))
        if not witness:
            continue
        delta = [k for k in names if m.concepts[k].values[a] != m.concepts[k].values[b]]
        edges.append(delta)
        covered = bool(set(known).intersection(delta))
        if not covered:
            remaining.append((a, b))
        cost = (covered, bool(delta),
                len(paths[a]) + len(paths[b]) + len(witness['actions']))
        if best is None or cost < best:
            best = cost
            example = dict(states=[a, b], record=m.records[a], histories=[paths[a], paths[b]],
                           continuation=witness['actions'], results=witness['results'], separated_by=delta)
    keys = keys_for(edges, names)
    usable = keys_for(edges, known)
    hints = history_candidates(graph, m.initial, remaining) if remaining else []
    if not edges:
        status = 'no_collision_on_listed_paths'
    elif usable:
        status = 'split_if_reported'
    elif keys:
        status = 'needs_evidence'
    else:
        status = 'missing_concept'
    return dict(hypothesis=name, status=status, reachable=len(paths),
                unreachable=sorted(set(m.records) - paths.keys()),
                same_record_pairs=len(pairs), collisions=len(edges), unresolved_pairs=len(remaining),
                witness=example, candidate_keys=keys[:5], reported_keys=usable[:5],
                keys_truncated=len(keys) > 5 or len(usable) > 5, history_hints=hints)


def question(m, names, comparisons):
    """Only rank concrete experiments with a shared prefix and defined results."""
    scenes = {}
    graphs = [m.graph(n) for n in names]
    for comparison in comparisons:
        if not comparison['witness']:
            continue
        states = [m.initial] * len(names)
        prefix = []
        for action in comparison['witness']['actions']:
            steps = [g[s].get(action) for g, s in zip(graphs, states)]
            if None in steps:
                break
            states, results = zip(*steps)
            prefix.append(action)
            if len(set(results)) > 1:
                scenes[tuple(prefix)] = dict(zip(names, results))
                break
    if not scenes:
        return None
    ordered = sorted(scenes, key=lambda seq: (len(seq), seq))
    worlds = {}
    for name in names:
        answers = {str(i): scenes[path][name] for i, path in enumerate(ordered)}
        worlds[name] = dict(answers=answers, effects=answers)
    ranking = hypothesis_space.analyze(worlds)
    if ranking['status'] != 'ask':
        return None
    chosen = ordered[int(ranking['ranked'][0]['question'])]
    return dict(actions=list(chosen), results=scenes[chosen],
                basis='仅按已找到的共同场景区分后果，不代表业务价值或用户偏好。')


def pending(m):
    names = ['base', *m.alternatives]
    comparisons = [impact(m, a, b) for a, b in combinations(names, 2)]
    return dict(requirement=m.requirement,
                assumptions={'base': m.assumption, **{k: v.assumption for k, v in m.alternatives.items()}},
                concepts={k: v.availability for k, v in m.concepts.items()},
                checks={n: {k: v for k, v in collisions(m, n).items()
                            if k in ('status', 'collisions', 'unresolved_pairs', 'unreachable')} for n in names},
                differences=[[c['left'], c['right']] for c in comparisons if c['witness']],
                coverage_gaps=[[c['left'], c['right']] for c in comparisons if c['one_sided_edges']],
                suggested_case=question(m, names, comparisons))
