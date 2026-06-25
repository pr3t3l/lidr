"""Cross-encoder reranker (recall-then-rerank).

Thin wrapper over a sentence-transformers CrossEncoder. Unlike the bi-encoder
used for retrieval (query and document embedded separately, then compared), a
cross-encoder scores the (query, document) pair jointly in one forward pass — far
more accurate at judging relevance, far too slow to run over the whole corpus.
Hence recall-then-rerank: a cheap branch recalls top-N candidates, the
cross-encoder re-scores only those N and we keep the top-k.

`sentence_transformers`/`torch` are imported lazily inside `get_reranker()` so the
API process starts without loading torch unless reranking is actually used.

Model: ms-marco-MiniLM-L-6-v2 — small, CPU-friendly English cross-encoder trained
on MS MARCO passage ranking. English to match this project's corpus.
"""
from __future__ import annotations

from functools import lru_cache

from app.retrieval.searchers import RetrievedChunk

RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


@lru_cache(maxsize=1)
def get_reranker():
    """Load the cross-encoder once per process (downloaded + cached on first use)."""
    from sentence_transformers import CrossEncoder  # lazy: avoids torch at import

    return CrossEncoder(RERANKER_MODEL)


def rerank(
    query: str, candidates: list[RetrievedChunk], top_k: int
) -> list[RetrievedChunk]:
    """Re-score (query, content) pairs with the cross-encoder; return top_k."""
    if not candidates:
        return []
    model = get_reranker()
    pairs = [(query, c.content) for c in candidates]
    scores = model.predict(pairs)  # higher = more relevant
    for chunk, score in zip(candidates, scores, strict=True):
        chunk.score = float(score)
    ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
    return ranked[:top_k]
