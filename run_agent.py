"""Run the estimation agent on a meeting transcript and print its reasoning trace.

Usage:
    # debug the loop mechanics cheaply
    uv run python run_agent.py examples/transcripts/sample_transcript_simple.txt --model gpt-5-mini
    # real run (default model = gpt-5, reasoning effort medium)
    uv run python run_agent.py examples/transcripts/sample_transcript_complex.txt
    # save the trace to a file
    uv run python run_agent.py <transcript> --out agent_trace_complex.txt

Requires a seeded Postgres (DATABASE_URL) and OPENAI_API_KEY.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.agent.loop import run_agent
from app.config import settings
from app.db.session import async_session_factory, engine


def render(result, model: str) -> str:
    lines: list[str] = []
    bar = "=" * 88
    lines.append(bar)
    lines.append(f"ESTIMATION AGENT — trace  (model={model}, steps={len(result.trace)}, "
                 f"stopped={result.stopped_reason})")
    lines.append(bar)
    prev_reasoning = None
    for s in result.trace:
        args = ", ".join(f"{k}={json.dumps(v)}" for k, v in s.arguments.items())
        lines.append(f"\nSTEP {s.step}")
        # Parallel tool calls in one turn share the same reasoning; show it once.
        if s.reasoning == prev_reasoning:
            lines.append("  reasoning:   (same turn as previous step)")
        else:
            lines.append(f"  reasoning:   {s.reasoning}")
            prev_reasoning = s.reasoning
        lines.append(f"  action:      {s.tool}({args})")
        lines.append(f"  observation: {s.observation}")
    lines.append(f"\n{bar}")
    lines.append("FINAL STRUCTURED ESTIMATE (from calculate_estimate)")
    lines.append(bar)
    if result.estimate:
        for b in result.estimate.get("breakdown", []):
            refs = b.get("reference_amounts", [])
            note = "" if refs else "  <- NO REFERENCE BUDGET"
            lines.append(
                f"  - {b['name']}: {b['estimated_amount']} h "
                f"(range {b['low']}-{b['high']}, n_refs={b['n_references']}){note}"
            )
        lines.append(f"  TOTAL: {result.estimate.get('total_estimated')} "
                     f"{result.estimate.get('unit', 'hours')}")
    else:
        lines.append("  (agent did not call calculate_estimate)")
    lines.append(f"\n{bar}")
    lines.append("AGENT FINAL MESSAGE")
    lines.append(bar)
    lines.append(result.final_text)
    return "\n".join(lines)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--model", default=settings.agent_model)
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    transcript = args.transcript.read_text(encoding="utf-8")
    async with async_session_factory() as session:
        result = await run_agent(session, transcript, model=args.model, effort=args.effort)
    await engine.dispose()

    output = render(result, args.model)
    print(output)
    if args.out:
        args.out.write_text(output, encoding="utf-8")
        print(f"\n[written] {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
