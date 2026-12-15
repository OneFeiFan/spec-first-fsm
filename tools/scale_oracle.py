"""Independent Z3 reference for tiny, valid nonnegative rational systems."""

from fractions import Fraction

import z3


def _endpoint(value):
    if z3.is_int_value(value):
        return str(value.as_long())
    if z3.is_rational_value(value):
        return str(Fraction(value.numerator_as_long(), value.denominator_as_long()))
    if str(value) == "oo":
        return None
    raise ValueError(f"Unexpected Z3 optimum {value!r}")


def oracle(fields, terms):
    """Return independent [min, max] bounds, or None for an infeasible system.

    Finite endpoints are reduced fraction strings. An unbounded maximum is None.
    All constraints are closed and linear with rational coefficients, so solving
    over the reals gives the same endpoints as solving over the rationals.
    """
    variables = {name: z3.Real(f"x_{i}") for i, name in enumerate(fields)}
    constraints = [x >= 0 for x in variables.values()]
    for op, name, *args in terms:
        x = variables[name]
        value = z3.RealVal(str(Fraction(args[-1])))
        if op == "ratio":
            constraints.append(x == variables[args[0]] * value)
        elif op == "eq":
            constraints.append(x == value)
        elif op == "ge":
            constraints.append(x >= value)
        elif op == "le":
            constraints.append(x <= value)
        else:
            raise ValueError(f"Unknown constraint {op!r}")

    bounds = {}
    for name, x in variables.items():
        bounds[name] = []
        # A fresh optimizer avoids lexicographic coupling between objectives.
        for minimize in (True, False):
            opt = z3.Optimize()
            opt.add(*constraints)
            objective = opt.minimize(x) if minimize else opt.maximize(x)
            status = opt.check()
            if status == z3.unsat:
                return None
            if status != z3.sat:
                raise RuntimeError(f"Z3 returned {status}: {opt.reason_unknown()}")
            bounds[name].append(_endpoint(objective.value()))
    return bounds


def cases():
    """Yield small deterministic (fields, terms) pairs without solving them."""
    # Absolute bounds, redundant constraints, and direct contradictions.
    yield ["a"], []
    yield ["a"], [["eq", "a", 0]]
    yield ["a"], [["eq", "a", "10/4"]]
    yield ["a"], [["ge", "a", "7/3"]]
    yield ["a"], [["le", "a", 0]]
    yield ["a"], [["ge", "a", 1], ["ge", "a", 2], ["le", "a", "5/2"]]
    yield ["a"], [["eq", "a", 2], ["eq", "a", "6/3"]]
    yield ["a"], [["le", "a", 1], ["ge", "a", "4/3"]]

    # Propagation in both directions across one ratio.
    for extra in (
        [],
        [["eq", "a", 3]],
        [["eq", "b", 4]],
        [["ge", "a", 1], ["le", "b", 7]],
        [["ge", "b", 1], ["le", "a", 7]],
        [["le", "b", 0]],
        [["ge", "a", 2], ["le", "b", 5]],
        [["eq", "b", 1], ["eq", "a", 1]],
    ):
        yield ["a", "b"], [["ratio", "b", "a", "5/2"], *extra]

    # A chain whose endpoints have equal scale.
    for extra in (
        [["ge", "a", "1/7"], ["le", "c", "3/7"]],
        [["ge", "c", 3], ["le", "b", 2]],
        [["le", "a", 3], ["ge", "b", "7/3"]],
        [["eq", "b", "5/11"]],
        [["eq", "c", 0], ["ge", "a", "1/1000"]],
        [["ratio", "c", "a", 1]],
        [["ratio", "a", "c", 2]],
        [["ratio", "a", "c", "1/2"], ["ge", "b", 1]],
    ):
        yield ["c", "a", "b"], [
            ["ratio", "c", "b", "3/2"],
            *extra,
            ["ratio", "b", "a", "2/3"],
        ]

    # Self-loops, repeated ratios, and cycles that force zero.
    yield ["a"], [["ratio", "a", "a", 1]]
    yield ["a"], [["ratio", "a", "a", "1/3"]]
    yield ["a"], [["eq", "a", 1], ["ratio", "a", "a", 2]]
    for extra in (
        [["ratio", "b", "a", "4/2"]],
        [["ratio", "a", "b", "1/2"], ["ge", "b", "3/5"]],
        [["ratio", "a", "b", 2]],
        [["ratio", "b", "a", 3], ["eq", "a", 0]],
        [["ratio", "b", "a", 3], ["ge", "b", "1/2"]],
    ):
        yield ["a", "b"], [["ratio", "b", "a", 2], *extra]

    # Independent components, including a free variable and a global conflict.
    yield ["a", "b", "c"], [["eq", "a", 1], ["ge", "b", 2]]
    for extra in (
        [["le", "a", 3], ["ge", "d", 4]],
        [["ratio", "a", "b", 1], ["eq", "c", 2]],
        [["eq", "b", 2], ["ge", "d", 3], ["le", "c", 1]],
    ):
        yield ["a", "b", "c", "d"], [
            ["ratio", "b", "a", 2],
            ["ratio", "d", "c", "1/3"],
            *extra,
        ]
