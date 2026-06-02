"""Router /embeddings/ingest."""
from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException

from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import (
    EMBEDDING_PRICE_USD_PER_M_TOKENS,
    OpenAIEmbedder,
)
from app.embedding_pipeline.schemas import (
    IngestRequest,
    IngestResponse,
    IngestStats,
)

log = structlog.get_logger(__name__)

router = APIRouter()


@router.post("/ingest", response_model=IngestResponse)
async def ingest(request: IngestRequest) -> IngestResponse:
    chunker = JSONStructuralChunker()
    embedder = OpenAIEmbedder()

    chunks = chunker.chunk(request.budgets)
    try:
        embedded = embedder.embed_many(chunks)
    except Exception as exc:  # noqa: BLE001
        log.exception("embeddings_ingest_failed", n_chunks=len(chunks))
        raise HTTPException(
            status_code=500,
            detail="Embedding pipeline failed; see server logs.",
        ) from exc

    total_tokens = sum(c.token_count for c in chunks)
    stats = IngestStats(
        total_budgets=len(request.budgets),
        total_chunks=len(chunks),
        total_tokens=total_tokens,
        estimated_cost_usd=round(
            total_tokens * EMBEDDING_PRICE_USD_PER_M_TOKENS / 1_000_000.0, 8
        ),
    )
    return IngestResponse(chunks=embedded, stats=stats)
