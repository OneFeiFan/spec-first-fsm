"""Synthesize bounded additive ranks by checking candidates against the supplied relation."""
import z3 as z

from proof_base import Unproved


MAX_COST = 10**12
TABLE_SIZE = 8


def _delta(x, y, costs):
    # A None key denotes a slope. Other keys are concrete Z3 literals from
    # witnessed edges. Unseen table entries have cost zero in this candidate.
    terms = []
    for (k, v), cost in costs.items():
        if not cost:
            continue
        if v is None:
            terms.append(cost * (x[k] - y[k]))
        else:
            terms.append(z.If(x[k] == v, cost, 0) - z.If(y[k] == v, cost, 0))
    return z.Sum(terms)


def _export(dom, linear, costs, lit, budget):
    # Subtracting a field constant preserves the checked difference on every edge.
    rank = {}
    for k, vals in dom.items():
        budget.left()
        if k in linear:
            slope = costs.get((k, None), 0)
            row = [slope * v for v in vals]
        else:
            row = [costs.get((k, lit(v)), 0) for v in vals]
        base = min(row)
        rank[k] = [c - base for c in row]
    return rank


def synthesize(dom, x, y, edge, budget, *, lit, rounds=48):
    """Return (rank or None, stats). Supply lit from the encoding of edge.

    Each round checks one candidate, starting with zero. Only an UNSAT
    non-decrease query yields a candidate. Failure of the template says
    nothing about whether the transition system terminates.
    """
    stats = dict(rounds=0, samples=0)
    try:
        budget.left()
        linear = {}
        for k, vals in dom.items():
            if type(vals[0]) is int and len(vals) > TABLE_SIZE and max(vals) - min(vals) + 1 == len(vals):
                linear[k] = MAX_COST // (len(vals) - 1)
        stats["linear_fields"] = list(linear)
        search, check = z.Solver(), z.Solver()
        check.add(edge)
        params = {}
        costs = {}

        def parameter(k, v):
            if (k, v) not in params:
                c = params[k, v] = z.FreshInt()
                lo, hi = (-linear[k], linear[k]) if k in linear else (0, MAX_COST)
                search.add(c >= lo, c <= hi)
            return params[k, v]

        for i in range(rounds):
            stats["rounds"] = i + 1
            check.push()
            check.add(_delta(x, y, costs) <= 0)
            if not budget.check(check):
                rank = _export(dom, linear, costs, lit, budget)
                budget.left()
                stats.update(status="candidate")
                return rank, stats
            witness = check.model()
            check.pop()
            stats["samples"] += 1
            if i + 1 == rounds:
                break

            # Fit all samples cumulatively. Allocate table entries only when a
            # changed value is observed, keeping the query small for wide domains.
            terms = []
            for k in dom:
                budget.left()
                a = witness.eval(x[k], model_completion=True)
                b = witness.eval(y[k], model_completion=True)
                if a.eq(b):
                    continue
                if k in linear:
                    terms.append((a.as_long() - b.as_long()) * parameter(k, None))
                else:
                    terms.append(parameter(k, a) - parameter(k, b))
            search.add(z.Sum(terms) > 0)
            if not budget.check(search):
                stats.update(status="template_unsat", reason="已采样的转移在当前有界加法模板内无解")
                return None, stats
            model = search.model()
            costs = {key: model.eval(c, model_completion=True).as_long() for key, c in params.items()}
        stats.update(status="round_limit", reason="达到候选检查轮数上限")
    except Unproved as exc:
        stats.update(status="unknown", reason=str(exc))
    return None, stats
