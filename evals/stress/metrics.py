"""Metricas del stress test.

Se ubican en `evals/stress/metrics.py` (no en `evals/metrics.py`) porque
dependen del shape de `turn_observed` y `session_snapshot`, no de
`EstimationResult`. Reusan el patron `MetricResult` (`name`, `score`,
`passed`, `details`).

Determinismo > sofisticacion: nada de embeddings ni LLM-as-judge. Match
exacto case-insensitive contra los campos del snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MetricResult:
    name: str
    score: float
    passed: bool
    details: dict[str, Any] = field(default_factory=dict)


def _bool_to_score(ok: bool) -> float:
    return 1.0 if ok else 0.0


class LatencyBudgetMetric:
    """1.0 si latency_ms <= budget_ms; 0.0 si no."""

    name = "latency_budget"

    def __init__(self, budget_ms: int) -> None:
        self.budget_ms = budget_ms

    def evaluate(self, observation: dict) -> MetricResult:
        latency = float(observation.get("latency_ms", 0.0))
        ok = latency <= self.budget_ms
        return MetricResult(
            name=self.name,
            score=_bool_to_score(ok),
            passed=ok,
            details={"latency_ms": latency, "budget_ms": self.budget_ms},
        )


class CostBudgetMetric:
    """1.0 si cost_usd <= budget_usd; 0.0 si no."""

    name = "cost_budget"

    def __init__(self, budget_usd: float) -> None:
        self.budget_usd = budget_usd

    def evaluate(self, observation: dict) -> MetricResult:
        cost = float(observation.get("cost_usd", 0.0))
        ok = cost <= self.budget_usd
        return MetricResult(
            name=self.name,
            score=_bool_to_score(ok),
            passed=ok,
            details={"cost_usd": cost, "budget_usd": self.budget_usd},
        )


_DEFAULT_DRIFT_FIELDS = ("summary", "anchors", "metadata")


def _haystack_from_snapshot(snapshot: dict, where: tuple[str, ...]) -> str:
    """Concatena los campos donde buscar el fact, en minusculas."""
    parts: list[str] = []
    md = snapshot.get("project_metadata") or {}
    if "metadata" in where and md:
        parts.append(str(md.get("project_name") or ""))
        parts.append(str(md.get("agreed_scope") or ""))
        parts.append(" ".join(md.get("mentioned_technologies") or []))
        if md.get("assumed_team_size") is not None:
            parts.append(str(md["assumed_team_size"]))
    if "anchors" in where:
        anchors = snapshot.get("anchors") or []
        parts.append(" ".join(str(a) for a in anchors))
    if "summary" in where:
        parts.append(str(snapshot.get("summary") or ""))
    # Como fallback util tambien miramos el historial visible: el fact pudo
    # haberse mencionado en un turno que aun esta en la ventana.
    history = snapshot.get("history") or []
    for msg in history:
        if isinstance(msg, dict):
            parts.append(str(msg.get("content") or ""))
    return " \n ".join(parts).lower()


class MemoryDriftMetric:
    """1.0 si el fact aparece (case-insensitive) en alguno de los campos
    indicados del snapshot; 0.0 si no.
    """

    name = "memory_drift"

    def __init__(self, fact: str, where: list[str] | None = None) -> None:
        self.fact = fact
        self.where: tuple[str, ...] = tuple(where or list(_DEFAULT_DRIFT_FIELDS))

    def evaluate(self, snapshot: dict) -> MetricResult:
        haystack = _haystack_from_snapshot(snapshot, self.where)
        needle = self.fact.lower().strip()
        ok = bool(needle) and needle in haystack
        return MetricResult(
            name=self.name,
            score=_bool_to_score(ok),
            passed=ok,
            details={"fact": self.fact, "found_in": list(self.where)},
        )


def evaluate_turn_metrics(
    *,
    observation: dict,
    snapshot: dict,
    expected_facts: list[str],
    latency_budget_ms: int,
    cost_budget_usd: float,
) -> dict[str, MetricResult]:
    """Helper que evalua las tres metricas de un turno en un solo sitio."""
    results: dict[str, MetricResult] = {
        "latency_budget": LatencyBudgetMetric(latency_budget_ms).evaluate(observation),
        "cost_budget": CostBudgetMetric(cost_budget_usd).evaluate(observation),
    }
    drift_scores: list[float] = []
    for fact in expected_facts:
        drift_scores.append(MemoryDriftMetric(fact).evaluate(snapshot).score)
    if drift_scores:
        avg = sum(drift_scores) / len(drift_scores)
        results["memory_drift"] = MetricResult(
            name="memory_drift",
            score=avg,
            passed=avg >= 0.5,
            details={"facts": expected_facts, "per_fact": drift_scores},
        )
    else:
        results["memory_drift"] = MetricResult(
            name="memory_drift", score=1.0, passed=True, details={"facts": []}
        )
    return results
