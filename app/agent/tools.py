"""Agent tools: JSON-Schema definitions (Responses API, flat + strict) and their
Python implementations.

Two tools do the work:
- `search_budgets` wraps the existing S10 hybrid+rerank retrieval — the agent only
  invokes it, it is not reimplemented here.
- `calculate_estimate` is a deterministic Python cost model (no LLM).

`validate_estimate` is the optional guardrail tool (final-step verification).

Tool *descriptions* are the only thing the model reads to decide when to call
each tool, so they are written for a model that sees the schema, not the code.
"""
from __future__ import annotations

import re
import statistics

from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.searchers import RetrievedChunk
from app.retrieval.service import retrieve

# Reasonable per-component sanity band (engineering hours) for validate_estimate.
MIN_REASONABLE_HOURS = 8
MAX_REASONABLE_HOURS = 4000

_COMPONENT_RE = re.compile(r"Component:\s*(.+)")


# --------------------------------------------------------------------------- #
# Tool schemas (Responses API: flat {type, name, description, parameters}).    #
# strict=True => every property is required and nullable-when-optional.        #
# --------------------------------------------------------------------------- #

SEARCH_BUDGETS_SCHEMA = {
    "type": "function",
    "name": "search_budgets",
    "description": (
        "Retrieve historical budget line items relevant to ONE project component or "
        "requirement, using hybrid semantic + keyword search over past budgets. Call it "
        "once per distinct component you need reference amounts for (e.g. call it "
        "separately for 'payments backend', 'mobile app' and 'ERP integration'). Returns "
        "matching historical components, each with a reference_amount in engineering hours "
        "and metadata (budget, sector, year)."
    ),
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "Natural-language description of the SINGLE component to find "
                    "precedents for, e.g. 'OAuth 2.0 authentication backend' or "
                    "'last-mile delivery driver mobile app'."
                ),
            },
            "filters": {
                "type": ["object", "null"],
                "description": "Optional metadata filters; pass null when not filtering.",
                "properties": {
                    "sector": {
                        "type": ["string", "null"],
                        "description": (
                            "Restrict to a client sector: finance, ecommerce, logistics, "
                            "healthcare, industrial, education, media, saas."
                        ),
                    },
                    "min_year": {
                        "type": ["integer", "null"],
                        "description": "Only include budgets from this year onward.",
                    },
                },
                "required": ["sector", "min_year"],
                "additionalProperties": False,
            },
        },
        "required": ["query", "filters"],
        "additionalProperties": False,
    },
}

CALCULATE_ESTIMATE_SCHEMA = {
    "type": "function",
    "name": "calculate_estimate",
    "description": (
        "Deterministically compute a partial or total estimate from components and the "
        "historical reference amounts you gathered with search_budgets. Does NOT call an "
        "LLM. Pass every component with the reference amounts (in hours) you found for it; "
        "returns a per-component breakdown (point estimate plus low/high range) and the "
        "total in hours."
    ),
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "components": {
                "type": "array",
                "description": "The components to estimate.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Component name, e.g. 'payments backend'.",
                        },
                        "reference_amounts": {
                            "type": "array",
                            "description": (
                                "Historical reference amounts in hours found via "
                                "search_budgets for this component. Empty if no precedent "
                                "was found."
                            ),
                            "items": {"type": "number"},
                        },
                    },
                    "required": ["name", "reference_amounts"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["components"],
        "additionalProperties": False,
    },
}

VALIDATE_ESTIMATE_SCHEMA = {
    "type": "function",
    "name": "validate_estimate",
    "description": (
        "Run guardrail checks over the FINAL estimate before returning it: flag components "
        "with no reference budget, per-component amounts outside a sane range, and a total "
        "that does not match the sum of the components. Call this once, as the last step, "
        "with the breakdown returned by calculate_estimate. Returns ok plus a list of issues."
    ),
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "components": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "estimated_amount": {"type": "number"},
                        "reference_amounts": {
                            "type": "array",
                            "items": {"type": "number"},
                        },
                    },
                    "required": ["name", "estimated_amount", "reference_amounts"],
                    "additionalProperties": False,
                },
            },
            "total_estimated": {"type": "number"},
        },
        "required": ["components", "total_estimated"],
        "additionalProperties": False,
    },
}

TOOL_SCHEMAS = [SEARCH_BUDGETS_SCHEMA, CALCULATE_ESTIMATE_SCHEMA, VALIDATE_ESTIMATE_SCHEMA]


# --------------------------------------------------------------------------- #
# Implementations                                                             #
# --------------------------------------------------------------------------- #

def _component_name(content: str) -> str | None:
    m = _COMPONENT_RE.search(content)
    return m.group(1).strip() if m else None


async def search_budgets(
    session: AsyncSession, query: str, filters: dict | None = None
) -> dict:
    """Wrap the S10 hybrid+rerank retrieval; shape results for the agent."""
    result = await retrieve(session, query, mode="hybrid", rerank=True, final_k=5)
    filters = filters or {}
    sector = filters.get("sector")
    min_year = filters.get("min_year")

    items = []
    for c in result.chunks:
        meta = c.metadata or {}
        if sector and str(meta.get("client_sector")) != str(sector):
            continue
        if min_year is not None and meta.get("year") is not None and meta["year"] < min_year:
            continue
        items.append(
            {
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "budget_id": meta.get("budget_id"),
                "sector": meta.get("client_sector"),
                "year": meta.get("year"),
                "component": _component_name(c.content),
                "reference_amount": meta.get("estimated_hours"),
                # With rerank=True this is the cross-encoder relevance logit.
                # Session 14 uses it to distinguish a real precedent from a
                # merely top-ranked result in a corpus that always returns k rows.
                "relevance_score": c.score,
                "snippet": " ".join(c.content.split())[:160],
            }
        )
    return {"query": query, "count": len(items), "items": items}


def calculate_estimate(components: list[dict]) -> dict:
    """Deterministic cost model: per-component point estimate = mean of references."""
    breakdown = []
    total = 0.0
    for comp in components:
        name = comp.get("name", "unknown")
        refs = [float(x) for x in comp.get("reference_amounts", [])]
        if refs:
            estimated = round(statistics.mean(refs), 1)
            low, high = min(refs), max(refs)
        else:
            estimated, low, high = 0.0, 0.0, 0.0
        total += estimated
        breakdown.append(
            {
                "name": name,
                "reference_amounts": refs,
                "n_references": len(refs),
                "estimated_amount": estimated,
                "low": low,
                "high": high,
            }
        )
    return {"unit": "hours", "breakdown": breakdown, "total_estimated": round(total, 1)}


def validate_estimate(components: list[dict], total_estimated: float) -> dict:
    """Guardrails: missing references, out-of-range amounts, inconsistent total."""
    issues = []
    running = 0.0
    for comp in components:
        name = comp.get("name", "unknown")
        est = float(comp.get("estimated_amount", 0))
        refs = comp.get("reference_amounts", [])
        running += est
        if not refs:
            issues.append({"component": name, "issue": "no reference budget found", "severity": "major"})
        if est < MIN_REASONABLE_HOURS or est > MAX_REASONABLE_HOURS:
            issues.append(
                {"component": name, "issue": f"estimate {est}h outside sane range "
                 f"[{MIN_REASONABLE_HOURS}, {MAX_REASONABLE_HOURS}]", "severity": "major"}
            )
    if abs(running - float(total_estimated)) > 0.5:
        issues.append(
            {"component": "TOTAL", "issue": f"total {total_estimated} != sum of components "
             f"{round(running, 1)}", "severity": "critical"}
        )
    ok = not any(i["severity"] in ("major", "critical") for i in issues)
    return {"ok": ok, "issue_count": len(issues), "issues": issues}


async def dispatch(session: AsyncSession, name: str, arguments: dict) -> dict:
    """Route a tool call from the agent to its implementation."""
    if name == "search_budgets":
        return await search_budgets(session, arguments["query"], arguments.get("filters"))
    if name == "calculate_estimate":
        return calculate_estimate(arguments["components"])
    if name == "validate_estimate":
        return validate_estimate(arguments["components"], arguments["total_estimated"])
    raise ValueError(f"unknown tool: {name!r}")
