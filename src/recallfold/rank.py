"""Ranking with no database: reciprocal-rank fusion, a gentle recency vote, the OUTDATED penalty and the MMR rerank.

Each hit is a dict with at least id, at (datetime), text and score; a superseded one also has superseded_by."""

from __future__ import annotations

from typing import Callable

RRF_K = 60                # reciprocal-rank fusion constant
RECENCY_WEIGHT = 0.08     # recency is a small third vote, over the candidates relevance found, and never adds one
OUTDATED_WEIGHT = 0.5     # a superseded memory's fused score is halved before the top-k cut
MMR_LAMBDA, MMR_POOL = 0.7, 30


def fuse(*lists: list[dict], recency: float = RECENCY_WEIGHT) -> list[dict]:
    """One list, best first: each hit scores 1/(RRF_K + rank) in every list that found it, plus
    recency/(RRF_K + its rank by time among the candidates)."""
    fused: dict[int, dict] = {}
    for hits in lists:
        for n, r in enumerate(hits, 1):
            hit = fused.setdefault(r["id"], {**r, "score": 0.0})
            hit["score"] += 1 / (RRF_K + n)
            if r.get("chunk") is not None and hit.get("chunk") is None:
                hit["chunk"] = r["chunk"]
    by_time = sorted(fused.values(), key=lambda r: (-r["at"].timestamp(), -r["id"]))
    for n, hit in enumerate(by_time, 1):
        hit["score"] += recency / (RRF_K + n)
    return order(list(fused.values()))


def order(hits: list[dict]) -> list[dict]:
    return sorted(hits, key=lambda r: (-r["score"], -r["at"].timestamp(), -r["id"]))


def demote_outdated(hits: list[dict], weight: float = OUTDATED_WEIGHT) -> list[dict]:
    """Scale each superseded hit's score by `weight` and order again. Called before the top-k cut, so a current
    decision can take the place its old version held; the old one is still in the list."""
    for hit in hits:
        if hit.get("superseded_by") is not None:
            hit["score"] *= weight
    return order(hits)


def diversify(hits: list[dict], limit: int, similar: Callable[[int, int], float], lam: float = MMR_LAMBDA) -> list[dict]:
    """Maximal marginal relevance over the head of the list (max(MMR_POOL, 3 * limit) hits): each next pick is the
    hit with the most lam * relevance - (1 - lam) * (its greatest similarity to a hit picked before it), ties to the
    fused order; the rest follow as they were. A fused score is ~0.01-0.03 while a similarity is 0-1, so relevance
    is min-max scaled to 0-1 over the head first. `similar(i, j)` compares head[i] and head[j]."""
    head = hits[:max(MMR_POOL, 3 * limit)]
    if len(head) < 2:
        return hits
    low, high = min(r["score"] for r in head), max(r["score"] for r in head)
    relevance = [(r["score"] - low) / (high - low) if high > low else 1.0 for r in head]
    penalty, left, picks = [0.0] * len(head), list(range(len(head))), []
    while left:
        pick = max(left, key=lambda n: (lam * relevance[n] - (1 - lam) * penalty[n], -n))
        picks.append(pick)
        left.remove(pick)
        for n in left:
            penalty[n] = max(penalty[n], similar(n, pick))
    return [head[n] for n in picks] + hits[len(head):]
