"""The two retrieval branches: dense (vector) and lexical (full-text).

Both return a ranked list of `RetrievedChunk` (best first). The branch-specific
score is kept for transparency, but RRF fusion downstream only uses the *rank*,
so the two incompatible scales (cosine distance vs ts_rank) never get compared
directly.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    chunk_type: str
    content: str
    metadata: dict
    score: float  # branch-specific: cosine distance, ts_rank, RRF score or rerank score


async def vector_search(
    session: AsyncSession, query_vector: list[float], limit: int
) -> list[RetrievedChunk]:
    """Dense branch: k nearest by cosine distance (lower = closer)."""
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
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        RetrievedChunk(
            chunk_id=r.id,
            document_id=r.document_id,
            chunk_type=r.chunk_type,
            content=r.content,
            metadata=r.metadata or {},
            score=float(r.distance),
        )
        for r in rows
    ]


# Lexical branch. plainto_tsquery sanitizes the raw text (punctuation, stop words)
# and stems via the 'english' config; we then rewrite its AND (`&`) operators to
# OR (`|`) so the branch favors recall (any salient term matches), leaving
# precision to RRF + reranking. NULLIF guards the all-stop-words case: an empty
# query string yields a NULL tsquery that matches nothing instead of erroring.
_LEXICAL_SQL = text(
    """
    WITH q AS (
        SELECT to_tsquery(
                   'english',
                   NULLIF(replace(plainto_tsquery('english', :raw)::text, ' & ', ' | '), '')
               ) AS tsq
    )
    SELECT c.id, c.document_id, c.chunk_type, c.content, c.metadata,
           ts_rank(c.content_tsv, q.tsq) AS rank
    FROM chunks c, q
    WHERE q.tsq IS NOT NULL AND c.content_tsv @@ q.tsq
    ORDER BY rank DESC
    LIMIT :limit
    """
)


async def lexical_search(
    session: AsyncSession, query_text: str, limit: int
) -> list[RetrievedChunk]:
    """Lexical branch: full-text keyword match ranked by ts_rank (higher = better)."""
    rows = (
        await session.execute(_LEXICAL_SQL, {"raw": query_text, "limit": limit})
    ).all()
    return [
        RetrievedChunk(
            chunk_id=r.id,
            document_id=r.document_id,
            chunk_type=r.chunk_type,
            content=r.content,
            metadata=r.metadata or {},
            score=float(r.rank),
        )
        for r in rows
    ]
