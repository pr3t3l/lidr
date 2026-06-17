"""Embedder OpenAI (text-embedding-3-small) con batching y retry simple."""
from __future__ import annotations

import asyncio
import time

import openai
import structlog

from app.config import settings
from app.embedding_pipeline.schemas import Chunk, EmbeddedChunk

log = structlog.get_logger(__name__)

# Precio actual de text-embedding-3-small (USD por 1M tokens de entrada).
# Constante de modulo: cambia con el tiempo. Fuente: openai.com/pricing.
EMBEDDING_PRICE_USD_PER_M_TOKENS = 0.02

DEFAULT_MODEL = "text-embedding-3-small"
DEFAULT_BATCH_SIZE = 100
RETRY_DELAYS_SECONDS = (1, 2, 4)


def _cost_usd(total_tokens: int) -> float:
    return total_tokens * EMBEDDING_PRICE_USD_PER_M_TOKENS / 1_000_000.0


class OpenAIEmbedder:
    """Cliente fino sobre la API de embeddings de OpenAI.

    `embed_many` agrupa chunks en lotes (default 100) para no martillear
    la API con peticiones serializadas. RateLimitError se reintenta tres
    veces con esperas 1s/2s/4s; el resto de errores se propagan.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        self.model = model
        self.batch_size = batch_size
        self._client = openai.OpenAI(api_key=settings.openai_api_key)

    # --- public ---

    def embed_one(self, text: str) -> list[float]:
        vectors = self._embed_texts([text])
        return vectors[0]

    def embed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        if not chunks:
            return []
        embedded: list[EmbeddedChunk] = []
        for start in range(0, len(chunks), self.batch_size):
            batch = chunks[start : start + self.batch_size]
            texts = [c.text for c in batch]
            vectors = self._embed_texts(texts)
            for chunk, vector in zip(batch, vectors, strict=True):
                embedded.append(
                    EmbeddedChunk(
                        chunk_id=chunk.chunk_id,
                        text=chunk.text,
                        metadata=chunk.metadata,
                        token_count=chunk.token_count,
                        embedding=vector,
                    )
                )
        return embedded

    # --- async wrappers ---
    # El cliente OpenAI es sincrono (usa time.sleep en los retries). Los endpoints
    # async lo invocan via asyncio.to_thread para no bloquear el event loop
    # mientras se espera la respuesta de la API.

    async def aembed_one(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.embed_one, text)

    async def aembed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        return await asyncio.to_thread(self.embed_many, chunks)

    # --- internal ---

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        last_error: Exception | None = None
        for attempt, wait in enumerate((0, *RETRY_DELAYS_SECONDS)):
            if wait:
                time.sleep(wait)
            started = time.perf_counter()
            try:
                response = self._client.embeddings.create(
                    model=self.model,
                    input=texts,
                )
            except openai.RateLimitError as exc:
                last_error = exc
                log.warning(
                    "embedding_rate_limited",
                    attempt=attempt,
                    next_wait_s=RETRY_DELAYS_SECONDS[attempt] if attempt < len(RETRY_DELAYS_SECONDS) else None,
                )
                continue
            latency_ms = (time.perf_counter() - started) * 1000.0
            total_tokens = getattr(response.usage, "total_tokens", 0) or 0
            log.info(
                "embedding_batch_completed",
                model=self.model,
                chunks=len(texts),
                total_tokens=total_tokens,
                latency_ms=round(latency_ms, 2),
            )
            return [item.embedding for item in response.data]
        assert last_error is not None
        raise last_error


_embedder: OpenAIEmbedder | None = None


def get_embedder() -> OpenAIEmbedder:
    """Singleton perezoso. Reutiliza un unico cliente OpenAI (y su pool httpx)
    entre requests, en lugar de instanciarlo en cada llamada al endpoint."""
    global _embedder
    if _embedder is None:
        _embedder = OpenAIEmbedder()
    return _embedder

