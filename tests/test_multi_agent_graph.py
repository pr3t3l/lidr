"""Offline integration tests for the Session 14 graph topology and HITL flow."""
from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import multi_agent
from app.graph.build import build_graph
from app.routers import graph_estimate

pytestmark = pytest.mark.asyncio


async def _fake_requirements(_state: dict) -> dict:
    return {
        "requirements": ["Build an authentication API"],
        "components": [{"name": "authentication backend", "category": "backend"}],
        "agent_contributions": [{
            "agent": "requirements_extractor",
            "summary": "1 requirement, 1 component",
        }],
    }


def _fake_budget(matches: list[dict]):
    async def worker(_state: dict) -> dict:
        return {
            "budget_matches": matches,
            "agent_contributions": [{
                "agent": "budget_searcher",
                "summary": f"{len(matches)} historical matches",
            }],
        }

    return worker


async def test_supervisor_routes_all_specialists_and_finishes(monkeypatch) -> None:
    monkeypatch.setattr(multi_agent, "requirements_extractor", _fake_requirements)
    monkeypatch.setattr(
        multi_agent,
        "budget_searcher",
        _fake_budget([{
            "component": "authentication backend",
            "reference_budget_id": "B-001",
            "amount": 120.0,
        }]),
    )
    graph = build_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "automatic"}}

    result = await graph.ainvoke({"transcript": "Build auth"}, config)

    assert result["status"] == "validated"
    assert result["confidence"] == 1.0
    assert result["estimate"]["total_estimated"] == 120.0
    assert [item["target"] for item in result["routing_history"]] == [
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
        "finalize",
    ]


@pytest.mark.parametrize(
    ("decision", "expected_status", "expected_total"),
    [
        ({"action": "approve", "notes": "accepted risk"}, "approved", 0.0),
        (
            {
                "action": "adjust",
                "notes": "reviewer supplied analogue",
                "estimate": {
                    "unit": "hours",
                    "breakdown": [{
                        "name": "authentication backend",
                        "reference_amounts": [],
                        "n_references": 0,
                        "estimated_amount": 80.0,
                        "low": 80.0,
                        "high": 80.0,
                    }],
                    "total_estimated": 80.0,
                },
            },
            "adjusted",
            80.0,
        ),
        ({"action": "reject", "notes": "insufficient detail"}, "rejected", None),
    ],
)
async def test_low_confidence_interrupts_and_resumes(
    monkeypatch,
    decision: dict,
    expected_status: str,
    expected_total: float | None,
) -> None:
    monkeypatch.setattr(multi_agent, "requirements_extractor", _fake_requirements)
    monkeypatch.setattr(multi_agent, "budget_searcher", _fake_budget([]))
    graph = build_graph(InMemorySaver())
    config = {"configurable": {"thread_id": f"hitl-{decision['action']}"}}

    paused = await graph.ainvoke({"transcript": "Unknown legacy integration"}, config)

    assert paused["status"] == "needs_review"
    assert paused["confidence"] == 0.0
    assert paused["__interrupt__"][0].value["reason"] == "low_confidence_estimate"

    resumed = await graph.ainvoke(Command(resume=decision), config)

    assert resumed["status"] == expected_status
    if expected_total is None:
        assert resumed["estimate"] is None
    else:
        assert resumed["estimate"]["total_estimated"] == expected_total
    assert resumed["human_decision"]["action"] == decision["action"]


async def test_tool_privilege_rejects_cross_agent_action() -> None:
    with pytest.raises(PermissionError, match="not allowed"):
        multi_agent._authorize_tool(  # noqa: SLF001 - security boundary under test
            "budget_searcher",
            "calculate_estimate",
            {"components": []},
        )


class _TestSaver(InMemorySaver):
    async def setup(self) -> None:
        return None


class _SaverContext:
    def __init__(self, saver: _TestSaver) -> None:
        self.saver = saver

    async def __aenter__(self) -> _TestSaver:
        return self.saver

    async def __aexit__(self, *_args) -> None:
        return None


async def test_http_contract_returns_pause_and_resumes(client, monkeypatch) -> None:
    saver = _TestSaver()
    monkeypatch.setattr(multi_agent, "requirements_extractor", _fake_requirements)
    monkeypatch.setattr(multi_agent, "budget_searcher", _fake_budget([]))
    monkeypatch.setattr(
        graph_estimate.AsyncPostgresSaver,
        "from_conn_string",
        lambda _uri: _SaverContext(saver),
    )
    monkeypatch.setattr(graph_estimate, "_setup_done", False)

    started = await client.post(
        "/estimate/graph",
        json={"transcript": "Unknown legacy integration", "estimation_id": "http-hitl"},
        headers={"X-Service-Token": "local-development-token"},
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "awaiting_human_review"
    assert started.json()["review"]["reason"] == "low_confidence_estimate"

    resumed = await client.post(
        "/estimate/graph/http-hitl/resume",
        json={"action": "approve", "notes": "reviewed"},
        headers={"X-Service-Token": "local-development-token"},
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "approved"
    assert resumed.json()["review"] is None


async def test_graph_endpoint_rejects_missing_service_token(client) -> None:
    response = await client.post(
        "/estimate/graph",
        json={"transcript": "Build auth"},
    )
    assert response.status_code == 401


async def test_graph_endpoint_rejects_invalid_service_token(client) -> None:
    response = await client.post(
        "/estimate/graph",
        json={"transcript": "Build auth"},
        headers={"X-Service-Token": "wrong"},
    )
    assert response.status_code == 401
