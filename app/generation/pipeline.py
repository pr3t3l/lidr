"""End-to-end estimate pipeline: retrieve -> generate -> verify citations.

Single entry point reused by the RAGAS harness and the citation-report demo.
Retrieval defaults to hybrid + rerank (the Session 10 pipeline); k is a bit wider
than the retrieval default so the generator has enough evidence to cite.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.generation.citations import CitationReport, verify_citations
from app.generation.generator import agenerate_estimate
from app.generation.schemas import Estimate
from app.retrieval.searchers import RetrievedChunk
from app.retrieval.service import retrieve

DEFAULT_MODE = "hybrid"
DEFAULT_RERANK = True
DEFAULT_K = 8


@dataclass
class EstimateRun:
    request_id: str
    estimate: Estimate
    chunks: list[RetrievedChunk]
    report: CitationReport


async def run_estimate(
    session: AsyncSession,
    query: str,
    *,
    request_id: str | None = None,
    mode: str = DEFAULT_MODE,
    rerank: bool = DEFAULT_RERANK,
    k: int = DEFAULT_K,
    model: str | None = None,
) -> EstimateRun:
    request_id = request_id or uuid.uuid4().hex[:12]
    retrieval = await retrieve(session, query, mode=mode, rerank=rerank, final_k=k)
    chunks = retrieval.chunks
    estimate = await agenerate_estimate(
        query, chunks, request_id=request_id, model=model
    )
    report = verify_citations(
        estimate, {str(c.chunk_id) for c in chunks}, request_id=request_id
    )
    return EstimateRun(request_id=request_id, estimate=estimate, chunks=chunks, report=report)
