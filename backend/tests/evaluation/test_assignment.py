"""The assignment solver against brute force."""

import random
from itertools import permutations

import pytest

from ledgerlens.evaluation.assignment import min_cost_assignment


def _brute_force_cost(cost: list[list[int]]) -> int:
    rows, cols = len(cost), len(cost[0])
    if rows <= cols:
        return min(
            sum(cost[r][c] for r, c in enumerate(p)) for p in permutations(range(cols), rows)
        )
    return min(sum(cost[r][c] for c, r in enumerate(p)) for p in permutations(range(rows), cols))


@pytest.mark.parametrize("seed", range(40))
def test_matches_brute_force_on_random_matrices(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - test data, not security-sensitive
    rows, cols = rng.randint(1, 5), rng.randint(1, 5)
    cost = [[rng.randint(-50, 50) for _ in range(cols)] for _ in range(rows)]

    pairs = min_cost_assignment(cost)

    assert len(pairs) == min(rows, cols)
    assert len({r for r, _ in pairs}) == len({c for _, c in pairs}) == len(pairs)
    assert sum(cost[r][c] for r, c in pairs) == _brute_force_cost(cost)


def test_empty_inputs() -> None:
    assert min_cost_assignment([]) == []
    assert min_cost_assignment([[]]) == []


def test_prefers_the_cheaper_crossing_pairing() -> None:
    assert min_cost_assignment([[5, 1], [1, 5]]) == [(0, 1), (1, 0)]
