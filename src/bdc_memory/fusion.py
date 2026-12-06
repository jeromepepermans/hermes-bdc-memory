"""Reciprocal Rank Fusion, with the contributions kept visible.

RRF is deliberately rank-based: it needs no comparable scores between a cosine
similarity and a BM25 sum, which is exactly the situation hybrid retrieval is in.
The implementation keeps how many rankings a document appears in, so a diagnostic
can answer the only question that matters after a bad result: *did the other
branch actually contribute?*
"""

from __future__ import annotations

from dataclasses import dataclass

RRF_K = 60


@dataclass(frozen=True)
class Fused:
    key: str
    score: float
    contributions: int
    ranks: tuple[int, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "score": round(self.score, 6),
            "contributions": self.contributions,
            "ranks": list(self.ranks),
        }


def rrf(rankings: list[list[str]], k: int = RRF_K, weights: list[float] | None = None) -> list[Fused]:
    """Fuse ranked key lists. Each list is ordered best first."""
    if not rankings:
        return []
    weights = weights or [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise ValueError("one weight per ranking is required")

    scores: dict[str, float] = {}
    counts: dict[str, int] = {}
    ranks: dict[str, list[int]] = {}
    for ranking, weight in zip(rankings, weights, strict=True):
        for position, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + weight / (k + position)
            counts[key] = counts.get(key, 0) + 1
            ranks.setdefault(key, []).append(position)

    fused = [
        Fused(key=key, score=score, contributions=counts[key], ranks=tuple(sorted(ranks[key])))
        for key, score in scores.items()
    ]
    return sorted(fused, key=lambda item: (-item.score, item.key))


def contributed_by(rankings: list[list[str]], key: str) -> list[int]:
    """Indices of the rankings that returned ``key``: the per-branch proof."""
    return [index for index, ranking in enumerate(rankings) if key in ranking]
