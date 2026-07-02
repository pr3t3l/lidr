"""Structured estimate generator (OpenAI Responses API, strict structured output).

Takes a project description plus the retrieved historical-budget chunks and
produces an `Estimate` whose every line item is attributed to the concrete
chunk(s) it was derived from. The retrieved chunks reach the prompt tagged with
their id, and the model is required to cite those ids and copy verbatim evidence
— per-line, checkable attribution instead of one coarse citation.
"""
from __future__ import annotations

import asyncio
import time

import openai
import structlog

from app.config import settings
from app.generation.schemas import Estimate
from app.retrieval.searchers import RetrievedChunk

log = structlog.get_logger(__name__)

SYSTEM_PROMPT = """You are an expert software estimator. You estimate a new project \
using ONLY the historical budget chunks provided in the context.

Rules:
- Break the project into components and emit one line item per component.
- For every line item, cite the chunk_id(s) from the context that support it, and \
copy the exact figure or span from that chunk into `evidence` — do NOT paraphrase.
- Cite ONLY chunk_ids that literally appear in the context headers. Never fabricate \
an id or cite a chunk that was not provided.
- Set grounded=true (and include at least one source) only when a retrieved chunk \
actually supports the line. If no provided chunk supports a component, set \
grounded=false, hours=0 and an empty sources list, and say in `rationale` that there \
is insufficient source data. Never invent hours out of thin air.
- Base every grounded number on the hours/figures found in the cited chunks."""


def assemble_context(chunks: list[RetrievedChunk]) -> str:
    """Render retrieved chunks with their ids so the model can cite them."""
    blocks = [
        f"[chunk_id={c.chunk_id} | document_id={c.document_id}]\n{c.content}"
        for c in chunks
    ]
    return "\n\n---\n\n".join(blocks)


_client: openai.OpenAI | None = None


def _get_client() -> openai.OpenAI:
    global _client
    if _client is None:
        _client = openai.OpenAI(api_key=settings.openai_api_key)
    return _client


def generate_estimate(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    request_id: str,
    model: str | None = None,
) -> Estimate:
    model = model or settings.generation_model
    context = assemble_context(chunks)
    user_content = (
        f"Project to estimate:\n{query}\n\n"
        "Retrieved historical budget chunks (cite these by chunk_id):\n\n"
        f"{context}"
    )

    started = time.perf_counter()
    response = _get_client().responses.parse(
        model=model,
        input=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        text_format=Estimate,
    )
    latency_ms = (time.perf_counter() - started) * 1000.0

    estimate = response.output_parsed
    usage = getattr(response, "usage", None)
    log.info(
        "estimate_generated",
        request_id=request_id,
        model=model,
        n_chunks=len(chunks),
        line_items=len(estimate.line_items),
        input_tokens=getattr(usage, "input_tokens", None),
        output_tokens=getattr(usage, "output_tokens", None),
        latency_ms=round(latency_ms, 2),
    )
    return estimate


async def agenerate_estimate(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    request_id: str,
    model: str | None = None,
) -> Estimate:
    """Async wrapper: the OpenAI call is sync, so run it off the event loop."""
    return await asyncio.to_thread(
        generate_estimate, query, chunks, request_id=request_id, model=model
    )
