"""Router POST /search: busqueda semantica sobre los chunks persistidos.

Embebe la query con el mismo modelo de la ingesta (text-embedding-3-small) y
resuelve los k chunks mas cercanos por distancia coseno via SQL. En esta fase
NO hay indice vectorial: Postgres hace sequential scan (baseline contra el que
mediremos el indice en directo).
"""
from __future__ import annotations

import time

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk
from app.db.session import get_session
from app.embedding_pipeline.embedder import get_embedder

log = structlog.get_logger(__name__)

router = APIRouter()


class SearchRequest(BaseModel):
    query: str
    k: int = Field(default=5, ge=1, le=50)


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_type: str
    content: str
    distance: float
    metadata: dict


class SearchResponse(BaseModel):
    query: str
    k: int
    search_time_ms: int
    results: list[SearchResult]


@router.post("/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    session: AsyncSession = Depends(get_session),
) -> SearchResponse:
    started = time.perf_counter()

    query_vector = await get_embedder().aembed_one(request.query)

    # Operador <=> (cosine_distance). Misma operator class que tendra el indice
    # HNSW (vector_cosine_ops) cuando se anada en directo, para que queden alineados.
    distance = Chunk.embedding.cosine_distance(query_vector)
    stmt = (
        select(
            Chunk.id,
            Chunk.document_id,
            Chunk.chunk_type,
            Chunk.content,
            Chunk.chunk_metadata.label("metadata"),
            distance.label("distance"),
        )
        .order_by(distance)
        .limit(request.k)
    )

    rows = (await session.execute(stmt)).all()
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))

    results = [
        SearchResult(
            chunk_id=row.id,
            document_id=row.document_id,
            chunk_type=row.chunk_type,
            content=row.content,
            distance=float(row.distance),
            metadata=row.metadata or {},
        )
        for row in rows
    ]

    log.info(
        "search_completed",
        k=request.k,
        results=len(results),
        search_time_ms=elapsed_ms,
    )
    return SearchResponse(
        query=request.query,
        k=request.k,
        search_time_ms=elapsed_ms,
        results=results,
    )
