"""Router POST /search: semantic / hybrid retrieval over the persisted chunks.

Session 08 shipped vector-only search. Session 10 adds two optional knobs that
make the 4 evaluation configs invocable from the endpoint without code changes:

    mode   = "vector" | "hybrid"   (hybrid = vector + lexical fused with RRF)
    rerank = false | true          (cross-encoder recall-then-rerank)

Defaults (vector, no rerank) preserve the Session 08 behavior and response.
"""
from __future__ import annotations

from typing import Literal

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.retrieval.service import retrieve

log = structlog.get_logger(__name__)

router = APIRouter()


class SearchRequest(BaseModel):
    query: str
    k: int = Field(default=5, ge=1, le=50)
    mode: Literal["vector", "hybrid"] = "vector"
    rerank: bool = False


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_type: str
    content: str
    # Generic ranking score; its meaning depends on the config: cosine distance
    # (lower=better) for plain vector, RRF score for hybrid, cross-encoder score
    # when reranked. `distance` is kept populated only in the plain-vector path
    # for backward compatibility with the Session 08 client.
    score: float
    distance: float | None = None
    metadata: dict


class SearchResponse(BaseModel):
    query: str
    k: int
    mode: str
    reranked: bool
    search_time_ms: float
    timings_ms: dict
    results: list[SearchResult]


@router.post("/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    session: AsyncSession = Depends(get_session),
) -> SearchResponse:
    result = await retrieve(
        session,
        request.query,
        mode=request.mode,
        rerank=request.rerank,
        final_k=request.k,
    )

    plain_vector = request.mode == "vector" and not request.rerank
    results = [
        SearchResult(
            chunk_id=c.chunk_id,
            document_id=c.document_id,
            chunk_type=c.chunk_type,
            content=c.content,
            score=c.score,
            distance=c.score if plain_vector else None,
            metadata=c.metadata or {},
        )
        for c in result.chunks
    ]

    log.info(
        "search_completed",
        mode=request.mode,
        reranked=request.rerank,
        k=request.k,
        results=len(results),
        search_time_ms=result.timings_ms["total"],
    )
    return SearchResponse(
        query=request.query,
        k=request.k,
        mode=request.mode,
        reranked=request.rerank,
        search_time_ms=result.timings_ms["total"],
        timings_ms=result.timings_ms,
        results=results,
    )
