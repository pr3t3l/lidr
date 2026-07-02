"""Structured estimate schema with line-level, verifiable source attribution.

Each line item carries its own sources (which retrieved chunk backs it and the
verbatim evidence), so citation is per-component and checkable — not one coarse
citation for the whole estimate.

The integrity rule (grounded => at least one source; not grounded => no sources
and no invented hours) is enforced *post-generation* in
`app.generation.citations.verify_citations`, not as a hard Pydantic validator: a
raising validator would crash the strict structured-output parse on a single
model slip, whereas we want that slip surfaced as a quality finding. Field types
are kept plain (no numeric/format constraints) for OpenAI strict structured
outputs; the field descriptions are what steer the model.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class SourceReference(BaseModel):
    chunk_id: str = Field(
        description="id of the retrieved chunk supporting this line, copied exactly as given in the context header"
    )
    document_id: str = Field(
        description="id of the historical budget document the chunk belongs to"
    )
    evidence: str = Field(
        description="verbatim span or figure copied from the source chunk that backs this line; do NOT paraphrase"
    )


class EstimateLineItem(BaseModel):
    component: str = Field(
        description="component being estimated, e.g. 'payments module', 'authentication'"
    )
    hours: float = Field(
        description="estimated hours for this component; must be 0 when grounded is false"
    )
    rationale: str = Field(
        description="short justification; for ungrounded lines, state explicitly that there is insufficient source data"
    )
    grounded: bool = Field(
        description="true only if backed by at least one retrieved source; false when no retrieved chunk supports it"
    )
    sources: list[SourceReference] = Field(
        description="supporting sources; non-empty if and only if grounded is true"
    )


class Estimate(BaseModel):
    summary: str = Field(description="one-paragraph summary of the estimate")
    line_items: list[EstimateLineItem] = Field(
        description="one entry per component of the project"
    )


def grounded_total_hours(estimate: Estimate) -> float:
    """Total hours counting only grounded lines (ungrounded lines contribute 0)."""
    return sum(li.hours for li in estimate.line_items if li.grounded)


def estimate_to_text(estimate: Estimate) -> str:
    """Flatten an Estimate to plain text (used as the RAGAS `answer` and in reports)."""
    lines = [f"Summary: {estimate.summary}", ""]
    for li in estimate.line_items:
        if li.grounded:
            cites = ", ".join(
                f"chunk {s.chunk_id} (doc {s.document_id})" for s in li.sources
            )
            lines.append(
                f"- {li.component}: {li.hours:g} h [sources: {cites}] — {li.rationale}"
            )
        else:
            lines.append(
                f"- {li.component}: insufficient source data (not estimated) — {li.rationale}"
            )
    lines.append("")
    lines.append(f"Total grounded hours: {grounded_total_hours(estimate):g}")
    return "\n".join(lines)
