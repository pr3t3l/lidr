import asyncio
import sys

from fastapi import Depends, FastAPI

# The LangGraph Postgres checkpointer uses psycopg async, which on Windows cannot
# run on the default ProactorEventLoop; select the SelectorEventLoop policy so the
# /estimate/graph endpoint works under `uv run uvicorn` on Windows too.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from app.embedding_pipeline.router import router as embeddings_router  # noqa: E402
from app.routers import estimations, graph_estimate, search, sessions  # noqa: E402
from app.security import verify_service_token  # noqa: E402

app = FastAPI(
    title="Estimador CAG",
    description="API para generar estimaciones de software con memoria conversacional",
    version="1.1.0",
)

app.include_router(
    estimations.router,
    prefix="/api/v1",
    tags=["estimaciones (legacy)"],
    dependencies=[Depends(verify_service_token)],
)

app.include_router(
    sessions.router,
    prefix="/sessions",
    tags=["sesiones conversacionales"],
)

app.include_router(
    embeddings_router,
    prefix="/embeddings",
    tags=["embeddings"],
)

app.include_router(
    search.router,
    tags=["search"],
)

app.include_router(
    graph_estimate.router,
    tags=["graph"],
    dependencies=[Depends(verify_service_token)],
)


@app.get("/health")
async def health_check():
    return {"status": "ok"}
