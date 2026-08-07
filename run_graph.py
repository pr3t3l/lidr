"""Run the LangGraph estimation flow on a transcript, with the Postgres
checkpointer and a Logfire trace (one span per node).

Usage:
    uv run python run_graph.py examples/transcripts/sample_transcript_complex.txt
    uv run python run_graph.py <transcript> --out graph_trace_complex.txt

Requires a seeded Postgres (DATABASE_URL) and OPENAI_API_KEY. Set LOGFIRE_TOKEN in
the environment to also send the trace to the Logfire cloud (shareable link);
without it, spans are printed to the console.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

# psycopg's async checkpointer cannot run on Windows' default ProactorEventLoop.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import logfire
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from opentelemetry.trace import format_trace_id

from app.graph.build import build_graph
from app.graph.observability import configure_observability, pg_checkpointer_uri


def summarize(result: dict, thread_id: str, trace_id: str | None = None) -> str:
    lines = ["", "=" * 80, f"GRAPH RUN SUMMARY  (thread_id={thread_id})", "=" * 80]
    if trace_id:
        lines.append(f"logfire trace_id: {trace_id}")
    lines.append(f"requirements: {len(result.get('requirements', []))}")
    for c in result.get("components", []):
        lines.append(f"  component: {c['name']} [{c['category']}]")
    lines.append(f"budget_matches (accumulator): {len(result.get('budget_matches', []))}")
    est = result.get("estimate") or {}
    interrupts = result.get("__interrupt__", ())
    status = "awaiting_human_review" if interrupts else result.get("status")
    lines.append(f"status: {status}")
    lines.append(f"confidence: {result.get('confidence')}")
    lines.append(f"estimate total: {est.get('total_estimated')} {est.get('unit', 'hours')}")
    for b in est.get("breakdown", []):
        flag = "" if b.get("reference_amounts") else "  <- no reference"
        lines.append(f"  - {b['name']}: {b['estimated_amount']}h{flag}")
    if result.get("errors"):
        lines.append("errors:")
        for e in result["errors"]:
            lines.append(f"  - {e}")
    if interrupts:
        payload = interrupts[0].value
        lines.append(f"interrupt reason: {payload.get('reason')}")
        lines.append(f"resume through POST /estimate/graph/{thread_id}/resume")
    return "\n".join(lines)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--thread-id", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    configure_observability()
    transcript = args.transcript.read_text(encoding="utf-8")
    thread_id = args.thread_id or uuid.uuid4().hex[:12]

    async with AsyncPostgresSaver.from_conn_string(pg_checkpointer_uri()) as checkpointer:
        await checkpointer.setup()  # idempotent: creates checkpoint tables on first run
        graph = build_graph(checkpointer)
        config = {"configurable": {"thread_id": thread_id}}
        with logfire.span("estimation_run", thread_id=thread_id) as root_span:
            trace_id = format_trace_id(root_span.get_span_context().trace_id)
            result = await graph.ainvoke({"transcript": transcript}, config)

    summary = summarize(result, thread_id, trace_id)
    print(summary)
    if args.out:
        args.out.write_text(summary, encoding="utf-8")
    logfire.force_flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
