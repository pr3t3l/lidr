"""Citation-verification demo on a real estimate (Part 1 deliverable evidence).

Runs the full pipeline on one query, prints the line-level cited estimate and the
CitationReport, then runs a negative control: it injects a fabricated chunk_id and
shows verify_citations flags it as a dangling citation.

Usage:
    uv run python -m evals.generation.verify_demo ["custom query"]
    (DATABASE_URL must point to the seeded Postgres; OPENAI_API_KEY set.)
"""
from __future__ import annotations

import asyncio
import sys

from app.db.session import async_session_factory, engine
from app.generation.citations import verify_citations
from app.generation.pipeline import run_estimate
from app.generation.schemas import SourceReference, estimate_to_text

DEFAULT_QUERY = (
    "Online store to sell products to consumers: product catalog, search, shopping "
    "cart, checkout with payment processing, and an admin panel to manage inventory."
)


async def main() -> int:
    query = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUERY
    async with async_session_factory() as session:
        run = await run_estimate(session, query, request_id="verify-demo")

    print(f"QUERY:\n{query}\n")
    print("ESTIMATE:")
    print(estimate_to_text(run.estimate))
    print(f"\nRETRIEVED chunk ids: {sorted(str(c.chunk_id) for c in run.chunks)}")
    print(f"\nCITATION REPORT: {run.report.counts()}  ok={run.report.ok}")
    for f in run.report.grounded_ok:
        print(f"  grounded_ok  | {f.component} -> {f.detail}")
    for f in run.report.insufficient:
        print(f"  insufficient | {f.component}")
    for f in run.report.dangling:
        print(f"  DANGLING     | {f.component} -> {f.detail}")

    # Negative control: fabricate a citation the retriever never returned.
    if run.estimate.line_items:
        line = run.estimate.line_items[0]
        line.grounded = True
        line.sources.append(
            SourceReference(chunk_id="000000", document_id="0", evidence="FABRICATED")
        )
        rep = verify_citations(
            run.estimate,
            {str(c.chunk_id) for c in run.chunks},
            request_id="verify-demo-negctl",
        )
        print(
            f"\nNEGATIVE CONTROL (injected fake chunk_id 000000): ok={rep.ok}  "
            f"dangling={[(f.component, f.detail) for f in rep.dangling]}"
        )

    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
