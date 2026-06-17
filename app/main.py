from fastapi import FastAPI

from app.embedding_pipeline.router import router as embeddings_router
from app.routers import estimations, search, sessions

app = FastAPI(
    title="Estimador CAG",
    description="API para generar estimaciones de software con memoria conversacional",
    version="1.1.0",
)

app.include_router(
    estimations.router,
    prefix="/api/v1",
    tags=["estimaciones (legacy)"],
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


@app.get("/health")
async def health_check():
    return {"status": "ok"}
