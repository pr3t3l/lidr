"""Typed shared blackboard for the multi-agent estimation graph.

Workers only return partial updates. Reducer-backed channels preserve historical
contributions and routing decisions so coordination remains auditable.
"""
from __future__ import annotations

import operator
from typing import Annotated, Literal, NotRequired, Optional, TypedDict


class Component(TypedDict):
    name: str
    category: str


class BudgetMatch(TypedDict):
    component: str
    reference_budget_id: str
    amount: float


class AgentContribution(TypedDict):
    agent: str
    summary: str


class RoutingDecision(TypedDict):
    target: str
    reason: str


class HumanDecision(TypedDict):
    action: Literal["approve", "adjust", "reject"]
    estimate: NotRequired[dict | None]
    notes: NotRequired[str | None]


class EstimationState(TypedDict):
    transcript: str
    requirements: list[str]
    components: list[Component]
    # Accumulator: grows as each component is searched (and, later, in parallel).
    budget_matches: Annotated[list[BudgetMatch], operator.add]
    estimate: Optional[dict]
    validation: Optional[dict]
    confidence: Optional[float]
    status: Optional[str]
    human_decision: Optional[HumanDecision]
    agent_contributions: Annotated[list[AgentContribution], operator.add]
    routing_history: Annotated[list[RoutingDecision], operator.add]
    errors: Annotated[list[str], operator.add]
