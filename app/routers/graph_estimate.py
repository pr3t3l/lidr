"""HTTP contract for starting and resuming the multi-agent estimation graph."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, model_validator

from app.graph.build import build_graph
from app.graph.observability import pg_checkpointer_uri

router = APIRouter()

_setup_done = False


class GraphEstimateRequest(BaseModel):
    transcript: str
    estimation_id: str | None = None


class HumanDecisionRequest(BaseModel):
    action: Literal["approve", "adjust", "reject"]
    estimate: dict | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def adjustment_requires_estimate(self):
        if self.action == "adjust" and self.estimate is None:
            raise ValueError("adjust decisions require a replacement estimate")
        return self


class GraphEstimateResponse(BaseModel):
    estimation_id: str
    status: str | None
    estimate: dict | None
    confidence: float | None = None
    review: dict | None = None


def _interrupt_payload(result: dict) -> dict | None:
    interrupts = result.get("__interrupt__", ())
    if not interrupts:
        return None
    first = interrupts[0]
    return first.value if hasattr(first, "value") else first.get("value")


def _response(result: dict, estimation_id: str) -> GraphEstimateResponse:
    review = _interrupt_payload(result)
    return GraphEstimateResponse(
        estimation_id=estimation_id,
        status="awaiting_human_review" if review else result.get("status"),
        estimate=result.get("estimate"),
        confidence=result.get("confidence"),
        review=review,
    )


async def _setup(checkpointer: AsyncPostgresSaver) -> None:
    global _setup_done
    if not _setup_done:
        await checkpointer.setup()
        _setup_done = True


@router.post("/estimate/graph", response_model=GraphEstimateResponse)
async def estimate_graph(request: GraphEstimateRequest) -> GraphEstimateResponse:
    estimation_id = request.estimation_id or uuid.uuid4().hex[:12]
    config = {"configurable": {"thread_id": estimation_id}}

    async with AsyncPostgresSaver.from_conn_string(pg_checkpointer_uri()) as checkpointer:
        await _setup(checkpointer)
        graph = build_graph(checkpointer)
        snapshot = await graph.aget_state(config)
        if snapshot.values:
            raise HTTPException(status_code=409, detail="estimation_id already exists")
        result = await graph.ainvoke({"transcript": request.transcript}, config)
    return _response(result, estimation_id)


@router.post(
    "/estimate/graph/{estimation_id}/resume",
    response_model=GraphEstimateResponse,
)
async def resume_estimate_graph(
    estimation_id: str,
    request: HumanDecisionRequest,
) -> GraphEstimateResponse:
    config = {"configurable": {"thread_id": estimation_id}}
    async with AsyncPostgresSaver.from_conn_string(pg_checkpointer_uri()) as checkpointer:
        await _setup(checkpointer)
        graph = build_graph(checkpointer)
        snapshot = await graph.aget_state(config)
        if not snapshot.values:
            raise HTTPException(status_code=404, detail="estimation not found")
        if not snapshot.interrupts:
            raise HTTPException(status_code=409, detail="estimation is not awaiting review")
        result = await graph.ainvoke(Command(resume=request.model_dump()), config)
    return _response(result, estimation_id)
