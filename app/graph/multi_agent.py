"""Supervisor/workers implementation for the Session 14 estimation graph.

The supervisor owns control flow. Each specialist has a declared, minimal tool
allow-list and returns only a partial blackboard update. The human-review gate is
the sole interrupt point and is resumable through the graph checkpointer.
"""
from __future__ import annotations

from typing import Literal

import logfire
import structlog
from langgraph.types import Command, interrupt

from app.agent.tools import calculate_estimate, search_budgets, validate_estimate
from app.config import settings
from app.db.session import async_session_factory
from app.graph.nodes import _parse
from app.graph.schemas import ComponentsOut, RequirementsOut
from app.graph.state import EstimationState

log = structlog.get_logger(__name__)

AgentName = Literal[
    "requirements_extractor",
    "budget_searcher",
    "estimate_generator",
    "coherence_validator",
]
RouteName = Literal[
    "requirements_extractor",
    "budget_searcher",
    "estimate_generator",
    "coherence_validator",
    "human_review_gate",
    "finalize",
    "__end__",
]

AGENT_TOOL_PRIVILEGES: dict[str, frozenset[str]] = {
    "supervisor": frozenset(),
    "requirements_extractor": frozenset(),
    "budget_searcher": frozenset({"search_budgets"}),
    "estimate_generator": frozenset({"calculate_estimate"}),
    "coherence_validator": frozenset({"validate_estimate"}),
}


def _authorize_tool(agent: str, tool: str, tool_input: dict) -> None:
    """Reject out-of-privilege actions before they reach an implementation."""
    if tool not in AGENT_TOOL_PRIVILEGES.get(agent, frozenset()):
        log.error("agent_tool_rejected", agent=agent, tool=tool, tool_input=tool_input)
        raise PermissionError(f"agent {agent!r} is not allowed to call {tool!r}")
    log.info("agent_tool_authorized", agent=agent, tool=tool, tool_input=tool_input)


def _completed(state: EstimationState, agent: AgentName) -> bool:
    return any(item["agent"] == agent for item in state.get("agent_contributions", []))


def supervisor(state: EstimationState) -> Command[RouteName]:
    """Choose the next specialist solely from persisted blackboard state."""
    if not _completed(state, "requirements_extractor"):
        target, reason = "requirements_extractor", "requirements are not extracted"
    elif not _completed(state, "budget_searcher"):
        target, reason = "budget_searcher", "historical precedents are not collected"
    elif not _completed(state, "estimate_generator"):
        target, reason = "estimate_generator", "estimate is not calculated"
    elif not _completed(state, "coherence_validator"):
        target, reason = "coherence_validator", "estimate is not validated"
    elif state.get("status") == "validated":
        target, reason = "finalize", "confidence and validation passed automatically"
    elif state.get("human_decision") is None:
        target, reason = "human_review_gate", "estimate requires a persisted human decision"
    else:
        target, reason = "finalize", "human decision is available"

    log.info("supervisor_route", target=target, reason=reason)
    logfire.info("supervisor route", target=target, reason=reason)
    return Command(
        goto=target,
        update={"routing_history": [{"target": target, "reason": reason}]},
    )


async def requirements_extractor(state: EstimationState) -> dict:
    """Model-only specialist: extract requirements and estimable components."""
    with logfire.span("agent: requirements_extractor"):
        requirements: RequirementsOut = await _parse(
            "You are a software requirements specialist. Extract atomic functional "
            "requirements from the transcript. Do not estimate and do not use tools.",
            state["transcript"],
            RequirementsOut,
        )
        req_text = "\n".join(f"- {item}" for item in requirements.requirements)
        components_out: ComponentsOut = await _parse(
            "You are a software architect working inside the requirements specialist. "
            "Group the supplied requirements into estimable components with a short name "
            "and a category. Do not estimate and do not use tools.",
            f"Requirements:\n{req_text}",
            ComponentsOut,
        )
        components = [
            {"name": item.name, "category": item.category}
            for item in components_out.components
        ]
        return {
            "requirements": requirements.requirements,
            "components": components,
            "agent_contributions": [{
                "agent": "requirements_extractor",
                "summary": f"{len(requirements.requirements)} requirements, {len(components)} components",
            }],
        }


async def budget_searcher(state: EstimationState) -> dict:
    """Retrieval specialist: it can call only ``search_budgets``."""
    with logfire.span("agent: budget_searcher"):
        matches: list[dict] = []
        discarded = 0
        async with async_session_factory() as session:
            for component in state.get("components", []):
                tool_input = {"query": component["name"], "filters": None}
                _authorize_tool("budget_searcher", "search_budgets", tool_input)
                result = await search_budgets(session, **tool_input)
                log.info(
                    "agent_tool_result",
                    agent="budget_searcher",
                    tool="search_budgets",
                    result_count=result["count"],
                )
                for item in result["items"]:
                    amount = item.get("reference_amount")
                    score = float(item.get("relevance_score", float("-inf")))
                    if amount is None or score < settings.precedent_score_threshold:
                        discarded += 1
                        continue
                    matches.append({
                        "component": component["name"],
                        "reference_budget_id": str(item.get("budget_id")),
                        "amount": float(amount),
                    })
        return {
            "budget_matches": matches,
            "agent_contributions": [{
                "agent": "budget_searcher",
                "summary": f"{len(matches)} reliable matches, {discarded} discarded",
            }],
        }


async def estimate_generator(state: EstimationState) -> dict:
    """Estimation specialist: it can call only ``calculate_estimate``."""
    with logfire.span("agent: estimate_generator"):
        by_component: dict[str, list[float]] = {
            component["name"]: [] for component in state.get("components", [])
        }
        for match in state.get("budget_matches", []):
            by_component.setdefault(match["component"], []).append(match["amount"])
        tool_input = {
            "components": [
                {"name": name, "reference_amounts": amounts}
                for name, amounts in by_component.items()
            ]
        }
        _authorize_tool("estimate_generator", "calculate_estimate", tool_input)
        estimate = calculate_estimate(**tool_input)
        log.info(
            "agent_tool_result",
            agent="estimate_generator",
            tool="calculate_estimate",
            total=estimate["total_estimated"],
        )
        return {
            "estimate": estimate,
            "agent_contributions": [{
                "agent": "estimate_generator",
                "summary": f"{estimate['total_estimated']} estimated hours",
            }],
        }


def _confidence(state: EstimationState, validation: dict) -> float:
    components = state.get("components", [])
    matched = {item["component"] for item in state.get("budget_matches", [])}
    coverage = len(matched) / len(components) if components else 0.0
    issue_penalty = min(0.5, validation.get("issue_count", 0) * 0.15)
    return round(max(0.0, min(1.0, coverage - issue_penalty)), 2)


async def coherence_validator(state: EstimationState) -> dict:
    """Validation specialist: it can call only ``validate_estimate``."""
    with logfire.span("agent: coherence_validator"):
        estimate = state.get("estimate") or {"breakdown": [], "total_estimated": 0.0}
        tool_input = {
            "components": estimate.get("breakdown", []),
            "total_estimated": estimate.get("total_estimated", 0.0),
        }
        _authorize_tool("coherence_validator", "validate_estimate", tool_input)
        validation = validate_estimate(**tool_input)
        confidence = _confidence(state, validation)
        needs_human = not validation["ok"] or confidence < settings.confidence_threshold
        status = "needs_review" if needs_human else "validated"
        errors = [f"validation: {issue['issue']}" for issue in validation["issues"]]
        log.info(
            "agent_tool_result",
            agent="coherence_validator",
            tool="validate_estimate",
            confidence=confidence,
            status=status,
        )
        update: dict = {
            "validation": validation,
            "confidence": confidence,
            "status": status,
            "agent_contributions": [{
                "agent": "coherence_validator",
                "summary": f"status={status}, confidence={confidence}",
            }],
        }
        if errors:
            update["errors"] = errors
        return update


def human_review_gate(state: EstimationState) -> Command[Literal["finalize"]]:
    """Pause low-confidence runs and fold the human decision into state on resume."""
    if state.get("status") == "validated":
        return Command(goto="finalize")

    decision = interrupt({
        "reason": "low_confidence_estimate",
        "estimate": state.get("estimate"),
        "validation": state.get("validation"),
        "confidence": state.get("confidence"),
        "allowed_actions": ["approve", "adjust", "reject"],
    })
    action = decision.get("action") if isinstance(decision, dict) else None
    if action not in {"approve", "adjust", "reject"}:
        raise ValueError("human decision action must be approve, adjust, or reject")
    if action == "adjust" and not decision.get("estimate"):
        raise ValueError("adjust decisions require a replacement estimate")

    update: dict = {"human_decision": decision}
    if action == "adjust":
        update["estimate"] = decision["estimate"]
    elif action == "reject":
        update["estimate"] = None
    return Command(goto="finalize", update=update)


def finalize(state: EstimationState) -> dict:
    decision = state.get("human_decision")
    if decision:
        status = {
            "approve": "approved",
            "adjust": "adjusted",
            "reject": "rejected",
        }[decision["action"]]
    else:
        status = "validated"
    log.info("estimation_finalized", status=status, confidence=state.get("confidence"))
    return {"status": status}
