"""Minimum-cost assignment (the Hungarian algorithm, O(n^2 m)) on integer costs.

Integer costs keep the result exact and deterministic; callers scale any similarity to integers.
Hand-written rather than importing SciPy: one small function does not justify that dependency.
"""

from collections.abc import Sequence


def min_cost_assignment(cost: Sequence[Sequence[int]]) -> list[tuple[int, int]]:
    """Pair rows with columns at minimum total cost.

    Every row is paired when there are no more rows than columns (and vice versa), so exactly
    ``min(rows, cols)`` pairs are returned, sorted by row. Callers drop pairs they do not accept.
    """
    rows = len(cost)
    cols = len(cost[0]) if rows else 0
    if rows == 0 or cols == 0:
        return []
    if rows > cols:
        transposed = [[cost[r][c] for r in range(rows)] for c in range(cols)]
        return sorted((r, c) for c, r in min_cost_assignment(transposed))

    # Potentials method with 1-based indexing; column 0 is a sentinel.
    # Larger than any reduced cost can become (potentials stay within the sum of |costs|).
    big = 4 * (1 + sum(abs(value) for row in cost for value in row))
    u = [0] * (rows + 1)
    v = [0] * (cols + 1)
    match = [0] * (cols + 1)  # match[c] = row assigned to column c (0 = none)
    way = [0] * (cols + 1)
    for row in range(1, rows + 1):
        match[0] = row
        col0 = 0
        min_v = [big] * (cols + 1)
        used = [False] * (cols + 1)
        while True:
            used[col0] = True
            row0 = match[col0]
            delta = big
            col1 = 0
            for col in range(1, cols + 1):
                if not used[col]:
                    reduced = cost[row0 - 1][col - 1] - u[row0] - v[col]
                    if reduced < min_v[col]:
                        min_v[col] = reduced
                        way[col] = col0
                    if min_v[col] < delta:
                        delta = min_v[col]
                        col1 = col
            for col in range(cols + 1):
                if used[col]:
                    u[match[col]] += delta
                    v[col] -= delta
                else:
                    min_v[col] -= delta
            col0 = col1
            if match[col0] == 0:
                break
        while col0:
            col1 = way[col0]
            match[col0] = match[col1]
            col0 = col1
    return sorted((match[col] - 1, col - 1) for col in range(1, cols + 1) if match[col])
