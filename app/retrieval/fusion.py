"""Reciprocal Rank Fusion (RRF).

Fuses several ranked lists into one using only the *rank position* of each item,
so rankings with incomparable score scales (cosine distance vs ts_rank) combine
cleanly. An item's fused score is sum over lists of 1 / (k + rank).

`k` is the smoothing constant: larger k flattens the contribution of top ranks
(rank position matters less); k=60 is the value from the original RRF paper and a
sane default. It is a function argument so the 4 configs can be reproduced and so
it can be tuned later.
"""
from __future__ import annotations

from app.retrieval.searchers import RetrievedChunk

DEFAULT_RRF_K = 60


def reciprocal_rank_fusion(
    rankings: list[list[RetrievedChunk]], k: int = DEFAULT_RRF_K
) -> list[RetrievedChunk]:
    fused_score: dict[int, float] = {}
    by_id: dict[int, RetrievedChunk] = {}

    for ranking in rankings:
        for rank, chunk in enumerate(ranking, start=1):
            fused_score[chunk.chunk_id] = fused_score.get(chunk.chunk_id, 0.0) + 1.0 / (
                k + rank
            )
            # Keep one representative object per chunk id (first seen is fine).
            by_id.setdefault(chunk.chunk_id, chunk)

    ordered = sorted(
        by_id.values(), key=lambda c: fused_score[c.chunk_id], reverse=True
    )
    for chunk in ordered:
        chunk.score = fused_score[chunk.chunk_id]
    return ordered
