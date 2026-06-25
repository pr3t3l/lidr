"""Retrieval orchestrator — the single entry point that realizes the 4 configs.

    config A = mode="vector", rerank=False
    config B = mode="hybrid", rerank=False
    config C = mode="vector", rerank=True
    config D = mode="hybrid", rerank=True

Recall-then-rerank: every config recalls `recall_k` (50) candidates first; with
rerank off we slice the top `final_k` (5) of that recall ranking, with rerank on
the cross-encoder re-scores the 50 and we keep the top 5. Per-stage timings are
returned so latency can be attributed (embedding vs DB vs rerank).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from time import perf_counter

from sqlalchemy.ext.asyncio import AsyncSession

from app.embedding_pipeline.embedder import get_embedder
from app.retrieval.fusion import DEFAULT_RRF_K, reciprocal_rank_fusion
from app.retrieval.reranker import rerank as rerank_chunks
from app.retrieval.searchers import RetrievedChunk, lexical_search, vector_search

DEFAULT_RECALL_K = 50
DEFAULT_FINAL_K = 5


@dataclass
class RetrievalResult:
    chunks: list[RetrievedChunk]
    mode: str
    reranked: bool
    timings_ms: dict[str, float]


def _ms(start: float) -> float:
    return round((perf_counter() - start) * 1000.0, 2)


async def retrieve(
    session: AsyncSession,
    query: str,
    *,
    mode: str = "vector",
    rerank: bool = False,
    recall_k: int = DEFAULT_RECALL_K,
    final_k: int = DEFAULT_FINAL_K,
    rrf_k: int = DEFAULT_RRF_K,
    query_vector: list[float] | None = None,
) -> RetrievalResult:
    if mode not in ("vector", "hybrid"):
        raise ValueError(f"unknown mode: {mode!r} (expected 'vector' or 'hybrid')")

    timings: dict[str, float] = {}
    t_total = perf_counter()

    # Query embedding (dense branch is used by both modes). The caller may pass a
    # precomputed vector — used by the eval harness to embed each query once and
    # isolate retrieval/rerank latency from the (config-invariant) embedding cost.
    if query_vector is None:
        t = perf_counter()
        query_vector = await get_embedder().aembed_one(query)
        timings["embed"] = _ms(t)
    else:
        timings["embed"] = 0.0

    if mode == "vector":
        t = perf_counter()
        candidates = await vector_search(session, query_vector, recall_k)
        timings["vector"] = _ms(t)
    else:  # hybrid
        t = perf_counter()
        dense = await vector_search(session, query_vector, recall_k)
        timings["vector"] = _ms(t)
        t = perf_counter()
        lexical = await lexical_search(session, query, recall_k)
        timings["lexical"] = _ms(t)
        t = perf_counter()
        candidates = reciprocal_rank_fusion([dense, lexical], k=rrf_k)[:recall_k]
        timings["fuse"] = _ms(t)

    if rerank:
        t = perf_counter()
        # Cross-encoder is sync (torch); offload so the event loop is not blocked.
        results = await asyncio.to_thread(rerank_chunks, query, candidates, final_k)
        timings["rerank"] = _ms(t)
    else:
        results = candidates[:final_k]

    timings["total"] = _ms(t_total)
    return RetrievalResult(
        chunks=results, mode=mode, reranked=rerank, timings_ms=timings
    )
