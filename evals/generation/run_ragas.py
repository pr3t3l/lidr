"""RAGAS evaluation of the estimate generator over the extended golden set.

For each golden query it runs the full pipeline (retrieve -> generate -> verify),
then feeds RAGAS the four inputs it needs — question, answer, contexts,
ground_truth — and computes the four metrics: faithfulness, answer_relevancy,
context_precision, context_recall. Judge = the configured OpenAI chat model;
embeddings = text-embedding-3-small.

Writes evals/generation/ragas_results.md (metrics table + citation summary).

Usage:
    uv sync --group ragas
    uv run --group ragas python -m evals.generation.run_ragas
    (DATABASE_URL must point to the seeded Postgres; OPENAI_API_KEY set.)
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import statistics
from pathlib import Path

from app.config import settings
from app.db.session import async_session_factory, engine
from app.generation.pipeline import run_estimate
from app.generation.schemas import estimate_to_text

GOLDEN = Path("evals/retrieval/golden_set.json")
OUT = Path("evals/generation/ragas_results.md")
METRIC_COLS = ["faithfulness", "answer_relevancy", "context_precision", "context_recall"]


async def collect() -> list[dict]:
    queries = json.loads(GOLDEN.read_text(encoding="utf-8"))["queries"]
    records: list[dict] = []
    async with async_session_factory() as session:
        for q in queries:
            run = await run_estimate(session, q["query"], request_id=q["id"])
            records.append(
                {
                    "id": q["id"],
                    "question": q["query"],
                    "answer": estimate_to_text(run.estimate),
                    "contexts": [c.content for c in run.chunks],
                    "ground_truth": q["ground_truth"],
                    "report": run.report.counts(),
                    "report_ok": run.report.ok,
                }
            )
    await engine.dispose()
    return records


def run_ragas(records: list[dict]):
    from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    from ragas import EvaluationDataset, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import (
        answer_relevancy,
        context_precision,
        context_recall,
        faithfulness,
    )
    from ragas.run_config import RunConfig

    os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
    llm = LangchainLLMWrapper(
        ChatOpenAI(model=settings.generation_model, api_key=settings.openai_api_key, temperature=0)
    )
    emb = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(model=settings.embeddings_model, api_key=settings.openai_api_key)
    )
    dataset = EvaluationDataset.from_list(
        [
            {
                "user_input": r["question"],
                "response": r["answer"],
                "retrieved_contexts": r["contexts"],
                "reference": r["ground_truth"],
            }
            for r in records
        ]
    )
    # Low concurrency avoids the rate-limit storm that makes the default 16 workers
    # retry-then-timeout; a generous per-job timeout covers the multi-step metrics.
    run_config = RunConfig(timeout=600, max_workers=2, max_retries=6, max_wait=90)
    return evaluate(
        dataset,
        metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
        llm=llm,
        embeddings=emb,
        run_config=run_config,
    )


def _fmt(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return "n/a"
    return "n/a" if math.isnan(f) else f"{f:.3f}"


def main() -> int:
    records = asyncio.run(collect())
    result = run_ragas(records)
    df = result.to_pandas()

    lines: list[str] = ["# Session 11 — RAGAS metrics (generation quality baseline)\n"]
    lines.append(
        f"Pipeline: hybrid+rerank retrieval (k=8) -> {settings.generation_model} generator "
        f"(Responses API, line-level citation). Judge: {settings.generation_model}; "
        f"embeddings: {settings.embeddings_model}. 5 golden queries + average.\n"
    )
    header = "| Query | " + " | ".join(METRIC_COLS) + " |"
    sep = "| --- | " + " | ".join("---" for _ in METRIC_COLS) + " |"
    lines += [header, sep]

    col_values: dict[str, list[float]] = {m: [] for m in METRIC_COLS}
    for i, r in enumerate(records):
        row = [r["id"]]
        for m in METRIC_COLS:
            v = df[m][i] if m in df.columns else None
            row.append(_fmt(v))
            try:
                fv = float(v)
                if not math.isnan(fv):
                    col_values[m].append(fv)
            except (TypeError, ValueError):
                pass
        lines.append("| " + " | ".join(row) + " |")

    avg = ["**average**"]
    for m in METRIC_COLS:
        avg.append(f"**{statistics.mean(col_values[m]):.3f}**" if col_values[m] else "n/a")
    lines.append("| " + " | ".join(avg) + " |")
    lines.append("")

    # Citation verification summary (Part 1) per query.
    lines.append("## Citation verification per query\n")
    lines.append("| Query | grounded_ok | dangling | insufficient | integrity_viol | ok |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for r in records:
        c = r["report"]
        lines.append(
            f"| {r['id']} | {c['grounded_ok']} | {c['dangling']} | {c['insufficient']} | "
            f"{c['integrity_violations']} | {'yes' if r['report_ok'] else 'NO'} |"
        )
    lines.append("")

    report = "\n".join(lines)
    OUT.write_text(report, encoding="utf-8")
    print(report)
    print(f"\n[written] {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
