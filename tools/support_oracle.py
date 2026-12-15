"""Enumerate small joint permission tables and compare adjacent inputs directly.

Row i encodes the facts in its bits. Bit j in allowed[i] admits the entire
permission vector j for that row. Both rows and vectors use bit 0 for index 0.
The limit applies to the original table, before conditioning on a permission.
"""

from itertools import product


MAX_FUNCTIONS = 100_000


def _vectors(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def _enumerate(n, k, allowed, condition):
    if any(type(x) is not int or x < 0 for x in (n, k)):
        raise ValueError("n and k must be nonnegative integers")
    allowed = tuple(allowed)
    if len(allowed) != 1 << n:
        raise ValueError("expected one row per fact assignment")
    if condition is not None:
        row, op = condition
        if type(row) is not int or not 0 <= row < len(allowed):
            raise ValueError("invalid row")
        if type(op) is not int or not 0 <= op < k:
            raise ValueError("invalid permission index")

    total = 1
    for mask in allowed:
        if type(mask) is not int or mask <= 0 or mask.bit_length() > 1 << k:
            raise ValueError("expected a nonempty mask of valid permission vectors")
        total *= mask.bit_count()
        if total > MAX_FUNCTIONS:
            raise ValueError(f"table exceeds {MAX_FUNCTIONS} complete functions")

    result = [0] * len(allowed)
    for f in product(*map(_vectors, allowed)):
        if condition is not None and not (f[row] >> op) & 1:
            continue
        support = 0
        for t in range(n):
            bit = 1 << t
            if any(f[i] != f[i ^ bit] for i in range(len(f)) if not i & bit):
                support |= bit
        result[support] += 1
    return result


def counts(n, k, allowed):
    """Return the number of legal functions for each exact support mask."""
    return _enumerate(n, k, allowed, None)


def split(n, k, allowed, row, op):
    """Count by exact support only when permission op is on at row."""
    return _enumerate(n, k, allowed, (row, op))
