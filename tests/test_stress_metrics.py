"""Tests unitarios de las metricas del stress test."""
from __future__ import annotations

from evals.stress.metrics import (
    CostBudgetMetric,
    LatencyBudgetMetric,
    MemoryDriftMetric,
)


def test_latency_budget_passes_under_budget() -> None:
    m = LatencyBudgetMetric(budget_ms=4000)
    r = m.evaluate({"latency_ms": 2500.0})
    assert r.passed
    assert r.score == 1.0


def test_latency_budget_fails_over_budget() -> None:
    m = LatencyBudgetMetric(budget_ms=4000)
    r = m.evaluate({"latency_ms": 5200.0})
    assert not r.passed
    assert r.score == 0.0
    assert r.details["budget_ms"] == 4000


def test_cost_budget_boundary_inclusive() -> None:
    # caso limite: cost == budget se considera pass (<=).
    m = CostBudgetMetric(budget_usd=0.01)
    r = m.evaluate({"cost_usd": 0.01})
    assert r.passed
    assert r.score == 1.0


def test_memory_drift_finds_fact_in_metadata() -> None:
    snapshot = {
        "project_metadata": {
            "project_name": "Nimbus",
            "mentioned_technologies": ["React", "FastAPI"],
            "agreed_scope": None,
            "assumed_team_size": None,
        }
    }
    assert MemoryDriftMetric("Nimbus").evaluate(snapshot).passed
    assert MemoryDriftMetric("react").evaluate(snapshot).passed


def test_memory_drift_misses_unknown_fact() -> None:
    snapshot = {
        "project_metadata": {
            "project_name": "Nimbus",
            "mentioned_technologies": [],
        },
        "history": [],
    }
    assert not MemoryDriftMetric("Atlas").evaluate(snapshot).passed


def test_memory_drift_falls_back_to_history() -> None:
    snapshot = {
        "project_metadata": {"project_name": None, "mentioned_technologies": []},
        "history": [
            {"role": "user", "content": "Necesitamos auditar accesos con audit log inmutable"}
        ],
    }
    assert MemoryDriftMetric("audit log").evaluate(snapshot).passed
