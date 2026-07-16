"""POST /estimate/graph — runs the LangGraph estimation flow.

Same outward contract as before: in goes a transcript, out comes the structured
estimate plus its `status`. The business backend never sees the graph underneath.
Each run gets a `thread_id` (the estimation id) so the Postgres checkpointer
persists its state.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel

from app.graph.build import build_graph
from app.graph.observability import pg_checkpointer_uri

router = APIRouter()

_setup_done = False


class GraphEstimateRequest(BaseModel):
    transcript: str
    estimation_id: str | None = None


class GraphEstimateResponse(BaseModel):
    estimation_id: str
    status: str | None
    estimate: dict | None


@router.post("/estimate/graph", response_model=GraphEstimateResponse)
async def estimate_graph(request: GraphEstimateRequest) -> GraphEstimateResponse:
    global _setup_done
    estimation_id = request.estimation_id or uuid.uuid4().hex[:12]

    async with AsyncPostgresSaver.from_conn_string(pg_checkpointer_uri()) as checkpointer:
        if not _setup_done:
            await checkpointer.setup()  # create checkpoint tables once
            _setup_done = True
        graph = build_graph(checkpointer)
        result = await graph.ainvoke(
            {"transcript": request.transcript},
            {"configurable": {"thread_id": estimation_id}},
        )

    return GraphEstimateResponse(
        estimation_id=estimation_id,
        status=result.get("status"),
        estimate=result.get("estimate"),
    )
