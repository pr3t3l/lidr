"""Carga el corpus de presupuestos en Postgres via POST /embeddings/ingest.

El endpoint ingesta UN documento (un presupuesto) por llamada, asi que este
helper recorre `data/budgets_sample.json` (15 presupuestos) y hace una peticion
por cada uno, sintetizando un `source_path` estable por presupuesto. Es
idempotente: un presupuesto ya ingestado devuelve 409 y se cuenta como skip.

Invoca la app FastAPI in-process (httpx.ASGITransport), igual que el runner de
stress de la Sesion 06: no requiere un servidor uvicorn aparte, solo Postgres
levantado y `OPENAI_API_KEY` en el entorno.

Uso:
    docker compose run --rm ai_service python ingest_corpus.py
    # o en local, con el Postgres dockerizado expuesto en localhost:5432:
    uv run python ingest_corpus.py
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from app.config import settings
from app.db.session import engine
from app.main import app

CORPUS_PATH = Path(__file__).resolve().parent / "data" / "budgets_sample.json"
DOCUMENT_TYPE = "historical_budget"


def _source_path(budget: dict) -> str:
    # Path sintetico y estable por presupuesto (clave de idempotencia).
    return f"data/budgets/{budget['budget_id']}.json"


async def main() -> int:
    budgets = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    target = settings.database_url.split("@")[-1]  # host:port/db, sin credenciales
    print(f"Ingesta del corpus -> POST /embeddings/ingest  (db: {target})")
    print(f"Presupuestos en {CORPUS_PATH.name}: {len(budgets)}\n")

    created = skipped = total_chunks = 0
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://ingest.local", timeout=120.0
    ) as client:
        for i, budget in enumerate(budgets, start=1):
            payload = {
                "source_path": _source_path(budget),
                "document_type": DOCUMENT_TYPE,
                "content": budget,
            }
            resp = await client.post("/embeddings/ingest", json=payload)
            body = resp.json()
            if resp.status_code == 200:
                created += 1
                total_chunks += body["chunks_created"]
                print(
                    f"[{i:2}/{len(budgets)}] {budget['budget_id']:<14} "
                    f"-> document_id={body['document_id']:<3} "
                    f"chunks={body['chunks_created']:<3} "
                    f"dim={body['embedding_dimension']} "
                    f"{body['ingestion_time_ms']}ms"
                )
            elif resp.status_code == 409:
                skipped += 1
                print(
                    f"[{i:2}/{len(budgets)}] {budget['budget_id']:<14} "
                    f"-> 409 ya ingestado (document_id={body.get('document_id')})"
                )
            else:
                print(
                    f"[{i:2}/{len(budgets)}] {budget['budget_id']:<14} "
                    f"-> ERROR {resp.status_code}: {body}"
                )
                return 1

    print(
        f"\nResumen: creados={created} | ya existentes={skipped} | "
        f"chunks totales={total_chunks}"
    )
    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
