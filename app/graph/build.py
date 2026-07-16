"""Assemble and compile the estimation graph.

    START -> extract_requirements -> classify_components -> search_budgets
          -> generate_estimate -> validate_and_consolidate -> [conditional] -> END

Level 3: the fixed `validate_and_consolidate -> END` edge is replaced by a
conditional edge — `validated` goes straight to END, `needs_review` routes through
`flag_review` first. (Retries, fallback and human-in-the-loop are the live session.)
"""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.graph.nodes import (
    classify_components,
    extract_requirements,
    flag_review,
    generate_estimate,
    route_after_validation,
    search_budgets,
    validate_and_consolidate,
)
from app.graph.state import EstimationState


def build_graph(checkpointer=None):
    builder = StateGraph(EstimationState)

    builder.add_node("extract_requirements", extract_requirements)
    builder.add_node("classify_components", classify_components)
    builder.add_node("search_budgets", search_budgets)  # sequential for now
    builder.add_node("generate_estimate", generate_estimate)
    builder.add_node("validate_and_consolidate", validate_and_consolidate)
    builder.add_node("flag_review", flag_review)

    builder.add_edge(START, "extract_requirements")
    builder.add_edge("extract_requirements", "classify_components")
    builder.add_edge("classify_components", "search_budgets")
    builder.add_edge("search_budgets", "generate_estimate")
    builder.add_edge("generate_estimate", "validate_and_consolidate")
    builder.add_conditional_edges(
        "validate_and_consolidate",
        route_after_validation,
        {"validated": END, "needs_review": "flag_review"},
    )
    builder.add_edge("flag_review", END)

    return builder.compile(checkpointer=checkpointer)
