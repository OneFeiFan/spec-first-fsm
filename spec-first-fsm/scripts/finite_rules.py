"""Exact, bounded Boolean rule induction. All columns below are finite truth sets.

A rule is a disjunction of conjunctions. The empty rule denies everything.
An empty conjunction permits everything. Absence of a result never means denial.
"""
from itertools import combinations, product

from premises import Limit
from spec_only import require


def complexity(rule):
    return len(rule), sum(map(len, rule)), rule


def keep(table, mask, rule):
    old = table.get(mask)
    if old is None or complexity(rule) < complexity(old):
        table[mask] = rule


def learn(rows, features, positive, negative, *, width, branches, budget):
    """All distinct behaviors on rows within the stated syntax. One witness each.

    rows are sets of true features in complete contexts. Constraints use row indices.
    Negative labels prune single clauses. Terms that cover no *known* positive may
    still matter for a question. Do not prune them by a minimum-cover heuristic.
    """
    require(type(width) is int and width >= 1 and type(branches) is int and branches >= 1,
            '每支条件数和分支数须为正整数')
    require(len(set(features)) == len(features), '测试字段重复')
    n = len(rows)
    require(all(type(i) is int and 0 <= i < n for i in positive | negative), '样例不在场景域')
    ones = sum(1 << i for i in positive)
    zeros = sum(1 << i for i in negative)
    if ones & zeros:
        return {}
    if n > 4096 or len(features) > 64 or branches > 12:
        raise Limit('规则学习超出有限场景、字段或分支预算')
    everything = (1 << n) - 1
    columns = {}
    for k in sorted(features):
        budget.check(n + 1)
        col = sum(1 << i for i, row in enumerate(rows) if k in row)
        columns[k], columns['!' + k] = col, everything ^ col
    clauses = {}
    for size in range(min(width, len(features)) + 1):
        for keys in combinations(sorted(features), size):
            for signs in product(('', '!'), repeat=size):
                budget.check(size + 1)
                clause = tuple(s + k for k, s in zip(keys, signs))
                mask = everything
                for lit in clause:
                    mask &= columns[lit]
                if mask and not mask & zeros:
                    keep(clauses, mask, (clause,))
                    if len(clauses) > 16384:
                        raise Limit('可区别的单支条件过多')
    # Equal masks are substitutable in every further OR. A wider syntactic
    # variant which agrees here cannot enable a new behavior on these rows.
    all_rules = {0: ()}
    frontier = all_rules.copy()
    for _ in range(branches):
        following = {}
        for prev, rule in frontier.items():
            for col, part in clauses.items():
                budget.check()
                joined = prev | col
                if joined not in all_rules:
                    keep(following, joined, tuple(sorted(rule + part)))
                    if len(following) + len(all_rules) > 16384:
                        raise Limit('可区别的候选行为过多，缩小场景或规则范围')
        all_rules.update(following)
        if not following:
            break
        frontier = following
    budget.check(len(all_rules))
    return {bits: rule for bits, rule in all_rules.items() if bits & ones == ones}


def matches(rule, row):
    return any(all((lit[0] != '!') == (lit.removeprefix('!') in row)
                   for lit in part) for part in rule)


def predicate(rule):
    """Compile a witness to the Boolean expression language of spec_only."""
    def join(op, args):
        if not args:
            return op == 'and'
        return args[0] if len(args) == 1 else [op, *args]

    def literal(name):
        return ['not', '$' + name[1:]] if name.startswith('!') else '$' + name

    return join('or', [join('and', [literal(x) for x in part]) for part in rule])


def closure_in(context, given, attrs):
    """Attribute derivation on a complete finite context, including empty extents."""
    selected = [row for row in context if given <= row]
    return frozenset.intersection(frozenset(attrs), *selected), len(selected)


def entail(start, implications, budget):
    """Least closure by forward chaining with a trace of contributing premises."""
    known = frozenset(start)
    used = []
    while True:
        changed = False
        for i, (premise, conclusion) in enumerate(implications):
            budget.check()
            if premise <= known and not conclusion <= known:
                known |= conclusion
                used.append(i)
                changed = True
        if not changed:
            return known, used


def basis(rows, attributes, budget):
    """Duquenne–Guigues basis. Return support counts so vacuity stays visible.

    Enumerating by size visits every strict subset first. A non-closed set is
    a pseudo-intent exactly when closed under earlier pseudo-intent rules.
    """
    attrs = sorted(attributes)
    require(len(attrs) == len(set(attrs)) and all(set(x) <= set(attrs) for x in rows),
            '属性表与样例字段不一致')
    if len(attrs) > 16:
        raise Limit('属性过多，先选与该决定有关的字段')
    implications, out = [], []
    for size in range(len(attrs) + 1):
        for part in combinations(attrs, size):
            budget.check(len(rows) + 1)
            x = frozenset(part)
            if any(x >= lhs and not rhs <= x for lhs, rhs in implications):
                budget.check(len(implications))
                continue
            budget.check(len(implications))
            closed, support = closure_in(rows, x, attrs)
            if x != closed:
                implications.append((x, closed - x))
                out.append({'when': sorted(x), 'add': sorted(closed - x),
                            'support': support, 'vacuous': support == 0})
    return out
