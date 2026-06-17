"""Demo de busqueda semantica: invoca POST /search con 5 queries representativas.

Reemplaza al `scripts/compare.py` de la Sesion 07 (que media similitud entre
pares de textos sueltos). Cada query ejercita el dataset desde un angulo
distinto. Para cada una imprime el top-5 con chunk_id, distance (4 decimales),
chunk_type y los primeros ~120 caracteres del content.

Invoca la app FastAPI in-process (httpx.ASGITransport): no requiere un servidor
uvicorn aparte, solo Postgres levantado, el corpus ya ingestado y
`OPENAI_API_KEY` en el entorno.

Uso:
    docker compose run --rm ai_service python query_examples.py
    # o en local:
    uv run python query_examples.py
"""
from __future__ import annotations

import asyncio
import logging

import httpx
import structlog

# Silencia los logs estructurados de la app (info) para que el stdout del script
# quede limpio: solo imprimimos los resultados formateados de /search.
structlog.configure(
    wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
)

from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402

K = 5
CONTENT_PREVIEW = 120

# (categoria, query). Las 5 angulan el corpus de forma distinta (ver README).
QUERIES: list[tuple[str, str]] = [
    (
        "1. Componente directo conocido (sanity check)",
        "REST API development with JWT authentication for financial sector",
    ),
    (
        "2. Reformulacion semantica (mismo concepto, otro vocabulario)",
        "secure backend service with token-based access control for banking applications",
    ),
    (
        "3. Dominio distinto (no deberia estar en el corpus)",
        "mobile application for restaurant reservations",
    ),
    (
        "4. Consulta ambigua (corta y generica)",
        "integration with external system",
    ),
    (
        "5. Consulta muy especifica (vocabulario tecnico preciso)",
        "migration from monolith to microservices architecture using Kubernetes",
    ),
]


def _preview(content: str) -> str:
    # El content del chunk es multilinea; lo colapsamos a una linea legible.
    flat = " ".join(content.split())
    return flat[:CONTENT_PREVIEW] + ("..." if len(flat) > CONTENT_PREVIEW else "")


def _print_results(payload: dict) -> None:
    results = payload["results"]
    print(f"    search_time_ms: {payload['search_time_ms']}  |  resultados: {len(results)}")
    if not results:
        print("    (sin resultados)")
        return
    for rank, r in enumerate(results, start=1):
        print(
            f"    {rank}. id={r['chunk_id']:<4} "
            f"d={r['distance']:.4f}  "
            f"{r['chunk_type']:<16} "
            f"{_preview(r['content'])}"
        )


async def main() -> int:
    bar = "=" * 92
    print(bar)
    print("ESTIMADOR CAG - Busqueda semantica  (POST /search)")
    print(f"k={K} | modelo: text-embedding-3-small | distancia: coseno (<=>) | sin indice (seq scan)")
    print(bar)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://search.local", timeout=120.0
    ) as client:
        for category, query in QUERIES:
            print(f"\n[{category}]")
            print(f'    query: "{query}"')
            resp = await client.post("/search", json={"query": query, "k": K})
            if resp.status_code != 200:
                print(f"    ERROR {resp.status_code}: {resp.json()}")
                return 1
            _print_results(resp.json())

    print(f"\n{bar}")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
