"""Reciprocal rank fusion (Cormack et al., 2009), used for hybrid BM25 + dense retrieval (M4).

score(d) = sum over rankings r containing d of 1 / (k + rank_r(d)), with ranks starting at 1.
RRF uses ranks only, so BM25 scores and cosine distances never need to be put on one scale.
k = 60 (EVALUATION §5) damps the influence of the very top ranks.
"""

from collections.abc import Sequence

RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[int]], *, k: int = RRF_K, limit: int | None = None
) -> list[tuple[int, float]]:
    """Fused (id, score), best first; ties broken by id. Each ranking lists ids best first."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        if len(set(ranking)) != len(ranking):
            raise ValueError("an id appears twice in one ranking")
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    fused = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    return fused if limit is None else fused[:limit]
