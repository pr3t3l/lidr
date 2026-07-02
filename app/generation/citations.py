"""Post-generation citation verification.

Walks every line of an estimate and checks each cited chunk_id against the set of
chunks that were actually handed to the LLM. A citation pointing at a chunk that
was never retrieved is a *dangling* citation — a hallucination wearing the costume
of rigor — and is reported as a quality failure, not hidden.

This pass also enforces the schema integrity rule that is deliberately NOT a hard
Pydantic validator (so it never crashes generation): grounded lines must cite at
least one source; ungrounded lines must carry no sources and no invented hours.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import structlog

from app.generation.schemas import Estimate

log = structlog.get_logger(__name__)

# line statuses
GROUNDED_OK = "grounded_ok"
DANGLING = "dangling"
INSUFFICIENT = "insufficient"
INTEGRITY_VIOLATION = "integrity_violation"


@dataclass
class LineFinding:
    index: int
    component: str
    status: str
    detail: str = ""


@dataclass
class CitationReport:
    total_lines: int
    grounded_ok: list[LineFinding] = field(default_factory=list)
    dangling: list[LineFinding] = field(default_factory=list)
    insufficient: list[LineFinding] = field(default_factory=list)
    integrity_violations: list[LineFinding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """No hallucinated citations and no integrity violations."""
        return not self.dangling and not self.integrity_violations

    def counts(self) -> dict[str, int]:
        return {
            "total": self.total_lines,
            "grounded_ok": len(self.grounded_ok),
            "dangling": len(self.dangling),
            "insufficient": len(self.insufficient),
            "integrity_violations": len(self.integrity_violations),
        }


def verify_citations(
    estimate: Estimate,
    retrieved_chunk_ids: set[str],
    *,
    request_id: str,
) -> CitationReport:
    """Flag any line whose cited chunk_id was never in the retrieved context."""
    report = CitationReport(total_lines=len(estimate.line_items))

    for i, li in enumerate(estimate.line_items):
        if not li.grounded:
            if li.sources or li.hours != 0:
                report.integrity_violations.append(
                    LineFinding(i, li.component, INTEGRITY_VIOLATION,
                                "ungrounded line carries sources or non-zero hours")
                )
            else:
                report.insufficient.append(
                    LineFinding(i, li.component, INSUFFICIENT, "insufficient source data")
                )
            continue

        # grounded == True
        if not li.sources:
            report.integrity_violations.append(
                LineFinding(i, li.component, INTEGRITY_VIOLATION,
                            "grounded line has no sources")
            )
            continue

        bad = sorted({s.chunk_id for s in li.sources if s.chunk_id not in retrieved_chunk_ids})
        if bad:
            report.dangling.append(
                LineFinding(i, li.component, DANGLING,
                            f"cited chunk_id(s) not in retrieved context: {bad}")
            )
        else:
            cited = sorted({s.chunk_id for s in li.sources})
            report.grounded_ok.append(
                LineFinding(i, li.component, GROUNDED_OK, f"cites {cited}")
            )

    log.info(
        "citation_verification" if report.ok else "citation_verification_failed",
        request_id=request_id,
        **report.counts(),
        dangling_components=[f.component for f in report.dangling],
        integrity_components=[f.component for f in report.integrity_violations],
    )
    return report
