"""Typed shared state for the estimation graph.

`budget_matches` and `errors` are accumulator channels (Annotated with
`operator.add`): each node returns a partial update and the reducer appends it to
what is already there, instead of overwriting. This is what lets `search_budgets`
(and, in the live session, parallel per-component branches) contribute matches
that merge into one list.
"""
from __future__ import annotations

import operator
from typing import Annotated, Optional, TypedDict


class Component(TypedDict):
    name: str
    category: str


class BudgetMatch(TypedDict):
    component: str
    reference_budget_id: str
    amount: float


class EstimationState(TypedDict):
    transcript: str
    requirements: list[str]
    components: list[Component]
    # Accumulator: grows as each component is searched (and, later, in parallel).
    budget_matches: Annotated[list[BudgetMatch], operator.add]
    estimate: Optional[dict]
    status: Optional[str]  # "validated" | "needs_review"
    errors: Annotated[list[str], operator.add]
