"""Router POST /embeddings/ingest.

Sesion 08: el endpoint deja de devolver chunks+vectores y pasa a persistir un
presupuesto como un `document` con sus `chunks` (cada uno con su embedding) en
una sola transaccion. Devuelve solo identificadores y metricas.
"""
from __future__ import annotations

import time

import structlog
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EMBEDDING_DIM, Chunk, Document
from app.db.session import get_session
from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import get_embedder
from app.embedding_pipeline.schemas import (
    Budget,
    DuplicateDocumentResponse,
    IngestDocumentRequest,
    IngestDocumentResponse,
)

log = structlog.get_logger(__name__)

router = APIRouter()

# Todos los chunks de un presupuesto son componentes. El tipo va en columna
# tipada (no en JSONB) porque es estable y se filtra por el en directo.
CHUNK_TYPE_BUDGET_COMPONENT = "budget_component"

# El chunker es stateless salvo por el tokenizador, que se resuelve una vez.
_chunker = JSONStructuralChunker()


def _document_metadata(budget: Budget) -> dict:
    """Metadata a nivel documento (no se duplica en cada chunk)."""
    return {
        "budget_id": budget.budget_id,
        "client_name": budget.client_metadata.name,
        "sector": budget.client_metadata.sector,
        "country": budget.client_metadata.country,
        "project_summary": budget.project_summary,
        "main_technology": budget.main_technology,
        "year": budget.year,
        "total_estimated_hours": budget.total_estimated_hours,
        "n_components": len(budget.components),
    }


@router.post(
    "/ingest",
    response_model=IngestDocumentResponse,
    responses={409: {"model": DuplicateDocumentResponse}},
)
async def ingest(
    request: IngestDocumentRequest,
    session: AsyncSession = Depends(get_session),
):
    started = time.perf_counter()

    # 1. Idempotencia: no re-ingestar un documento ya presente.
    existing_id = await session.scalar(
        select(Document.id).where(Document.source_path == request.source_path)
    )
    if existing_id is not None:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Document already ingested",
                "document_id": existing_id,
            },
        )

    budget = request.content

    # 2. Crear la fila documents y obtener su id (flush, aun sin commit).
    document = Document(
        source_path=request.source_path,
        document_type=request.document_type,
        doc_metadata=_document_metadata(budget),
    )
    session.add(document)
    await session.flush()

    # 3. Chunker estructural sobre el JSON del presupuesto.
    chunks = _chunker.chunk([budget])

    # 4. Embedder por lotes: un unico embeddings.create con un array de inputs.
    #    Si esto falla, la sesion se cierra sin commit y el INSERT del documento
    #    (paso 2) se revierte -> no quedan documents huerfanos sin chunks.
    embedded = await get_embedder().aembed_many(chunks)

    # 5. Todas las filas chunks con add_all.
    session.add_all(
        [
            Chunk(
                document_id=document.id,
                chunk_type=CHUNK_TYPE_BUDGET_COMPONENT,
                content=ec.text,
                embedding=ec.embedding,
                chunk_metadata=ec.metadata,
            )
            for ec in embedded
        ]
    )

    # 6. Commit: documento + chunks en una sola transaccion.
    await session.commit()

    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    dimension = len(embedded[0].embedding) if embedded else EMBEDDING_DIM

    log.info(
        "document_ingested",
        document_id=document.id,
        source_path=request.source_path,
        chunks_created=len(embedded),
        ingestion_time_ms=elapsed_ms,
    )
    return IngestDocumentResponse(
        document_id=document.id,
        chunks_created=len(embedded),
        embedding_dimension=dimension,
        ingestion_time_ms=elapsed_ms,
    )
