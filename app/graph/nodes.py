"""Graph nodes: pure async functions that take the state and return a PARTIAL
update. Each wraps existing S9-S12 logic and is traced with a per-node Logfire span.

    extract_requirements  -> LLM: transcript -> requirements
    classify_components   -> LLM: requirements -> components (name + category)
    search_budgets        -> wraps S10 hybrid+rerank retrieval, one component at a time
    generate_estimate     -> deterministic consolidation (S12 calculate_estimate)
    validate_and_consolidate -> guardrails (S12 validate_estimate) + status
    flag_review           -> Level-3 conditional target for needs_review
"""
from __future__ import annotations

import asyncio

import logfire
import openai
import structlog

from app.agent.tools import calculate_estimate, validate_estimate
from app.config import settings
from app.db.session import async_session_factory
from app.graph.schemas import ComponentsOut, RequirementsOut
from app.retrieval.service import retrieve

log = structlog.get_logger(__name__)

_client: openai.OpenAI | None = None


def _get_client() -> openai.OpenAI:
    global _client
    if _client is None:
        _client = openai.OpenAI(api_key=settings.openai_api_key)
    return _client


async def _parse(system: str, user: str, schema):
    """One structured Responses-API call, off the event loop (SDK is sync)."""
    def _call():
        return _get_client().responses.parse(
            model=settings.generation_model,
            input=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            text_format=schema,
        )

    response = await asyncio.to_thread(_call)
    return response.output_parsed


async def extract_requirements(state: dict) -> dict:
    with logfire.span("node: extract_requirements"):
        parsed: RequirementsOut = await _parse(
            "You are a software analyst. Read the client meeting transcript and list the "
            "concrete functional requirements, one capability per item. Do not estimate.",
            state["transcript"],
            RequirementsOut,
        )
        logfire.info("requirements extracted", count=len(parsed.requirements))
        return {"requirements": parsed.requirements}


async def classify_components(state: dict) -> dict:
    with logfire.span("node: classify_components"):
        reqs = "\n".join(f"- {r}" for r in state["requirements"])
        parsed: ComponentsOut = await _parse(
            "You are a software architect. Group the requirements into distinct, "
            "estimable components, each with a name and a category "
            "(backend, frontend, mobile, integration, data, payments, infrastructure, other).",
            f"Requirements:\n{reqs}",
            ComponentsOut,
        )
        components = [{"name": c.name, "category": c.category} for c in parsed.components]
        logfire.info("components classified", count=len(components))
        return {"components": components}


async def search_budgets(state: dict) -> dict:
    """Sequential for now (parallel per-component via Send API is the live session)."""
    with logfire.span("node: search_budgets"):
        matches: list[dict] = []
        async with async_session_factory() as session:
            for component in state["components"]:
                result = await retrieve(
                    session, component["name"], mode="hybrid", rerank=True, final_k=3
                )
                for chunk in result.chunks:
                    meta = chunk.metadata or {}
                    matches.append(
                        {
                            "component": component["name"],
                            "reference_budget_id": str(meta.get("budget_id")),
                            "amount": float(meta.get("estimated_hours") or 0.0),
                        }
                    )
        logfire.info("budget matches found", count=len(matches))
        # Reducer (operator.add) merges this into the accumulator channel.
        return {"budget_matches": matches}


async def generate_estimate(state: dict) -> dict:
    with logfire.span("node: generate_estimate"):
        by_component: dict[str, list[float]] = {}
        for m in state["budget_matches"]:
            by_component.setdefault(m["component"], []).append(m["amount"])
        components = [
            {"name": name, "reference_amounts": amounts}
            for name, amounts in by_component.items()
        ]
        estimate = calculate_estimate(components)  # deterministic, no LLM
        logfire.info("estimate generated", total=estimate["total_estimated"])
        return {"estimate": estimate}


async def validate_and_consolidate(state: dict) -> dict:
    with logfire.span("node: validate_and_consolidate"):
        estimate = state.get("estimate") or {"breakdown": [], "total_estimated": 0.0}
        report = validate_estimate(
            estimate.get("breakdown", []), estimate.get("total_estimated", 0.0)
        )
        status = "validated" if report["ok"] else "needs_review"
        update: dict = {"status": status}
        if not report["ok"]:
            update["errors"] = [f"validation: {i['issue']}" for i in report["issues"]]
        logfire.info("estimate validated", status=status, issues=report["issue_count"])
        return update


async def flag_review(state: dict) -> dict:
    """Level-3 conditional target: reached only when validation did not pass."""
    with logfire.span("node: flag_review"):
        logfire.warn("estimate flagged for manual review")
        return {"errors": ["estimate routed to needs_review (manual review required)"]}


def route_after_validation(state: dict) -> str:
    """Conditional edge: 'validated' -> END, 'needs_review' -> flag_review."""
    return "needs_review" if state.get("status") == "needs_review" else "validated"
