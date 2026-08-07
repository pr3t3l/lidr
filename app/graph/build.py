"""Assemble the Session 14 supervisor/workers graph."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.graph import multi_agent
from app.graph.state import EstimationState


def build_graph(checkpointer=None):
    builder = StateGraph(EstimationState)
    workers = (
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
    )

    builder.add_node(
        "supervisor",
        multi_agent.supervisor,
        destinations=workers + ("human_review_gate", "finalize"),
    )
    for worker in workers:
        builder.add_node(worker, getattr(multi_agent, worker))
        builder.add_edge(worker, "supervisor")

    builder.add_node(
        "human_review_gate",
        multi_agent.human_review_gate,
        destinations=("finalize",),
    )
    builder.add_node("finalize", multi_agent.finalize)

    builder.add_edge(START, "supervisor")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)
