"""Measure the 4 retrieval configs against the golden set.

    A = vector,  no rerank
    B = hybrid,  no rerank
    C = vector,  rerank
    D = hybrid,  rerank

Metric: precision@5 (a top-5 chunk is relevant if its document_id belongs to a
hand-annotated relevant budget) and per-query latency. Each query is embedded
once and the vector reused across configs/repeats, so the reported latency is the
retrieval+rerank cost and excludes the config-invariant embedding call (reported
separately). Latency per (config, query) is the median of REPEATS runs.

Writes a markdown report to evals/retrieval/results.md and prints it.

Usage:
    uv run python -m evals.retrieval.run_eval
    (DATABASE_URL must point to the seeded Postgres; reranker downloaded once.)
"""
from __future__ import annotations

import asyncio
import json
import statistics
from pathlib import Path
from time import perf_counter

from app.db.session import async_session_factory, engine
from app.embedding_pipeline.embedder import get_embedder
from app.retrieval.reranker import get_reranker
from app.retrieval.service import retrieve

HERE = Path(__file__).parent
GOLDEN = HERE / "golden_set.json"
REPORT = HERE / "results.md"
FINAL_K = 5
REPEATS = 3

# config -> (mode, rerank)
CONFIGS: dict[str, tuple[str, bool]] = {
    "A": ("vector", False),
    "B": ("hybrid", False),
    "C": ("vector", True),
    "D": ("hybrid", True),
}
CONFIG_LABEL = {
    "A": "Vector · no rerank",
    "B": "Hybrid · no rerank",
    "C": "Vector · rerank",
    "D": "Hybrid · rerank",
}


def precision_at_k(chunks, relevant_docs: set[int], k: int = FINAL_K) -> float:
    hits = sum(1 for c in chunks[:k] if c.document_id in relevant_docs)
    return hits / k


async def main() -> int:
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    queries = data["queries"]

    # Warm up the cross-encoder (exclude one-time model load from timings).
    get_reranker()
    embedder = get_embedder()

    # Embed each query once; reuse the vector across configs/repeats.
    qvec: dict[str, list[float]] = {}
    embed_ms: list[float] = []
    for q in queries:
        t = perf_counter()
        qvec[q["id"]] = await embedder.aembed_one(q["query"])
        embed_ms.append((perf_counter() - t) * 1000.0)

    async with async_session_factory() as session:
        # Warm DB connection + rerank code path once.
        await retrieve(
            session, queries[0]["query"], mode="hybrid", rerank=True,
            query_vector=qvec[queries[0]["id"]], final_k=FINAL_K,
        )

        # cfg -> qid -> {p5, lat, docs}
        per: dict[str, dict[str, dict]] = {c: {} for c in CONFIGS}
        for cfg, (mode, rr) in CONFIGS.items():
            for q in queries:
                lats, res = [], None
                for _ in range(REPEATS):
                    res = await retrieve(
                        session, q["query"], mode=mode, rerank=rr,
                        query_vector=qvec[q["id"]], final_k=FINAL_K,
                    )
                    lats.append(res.timings_ms["total"])
                per[cfg][q["id"]] = {
                    "p5": precision_at_k(res.chunks, set(q["relevant_documents"])),
                    "lat": round(statistics.median(lats), 2),
                    "docs": [c.document_id for c in res.chunks],
                }

    await engine.dispose()

    # ---- build report ----
    qids = [q["id"] for q in queries]
    lines: list[str] = []
    lines.append("# Session 10 — Retrieval evaluation (A/B/C/D)\n")
    lines.append(
        f"Corpus: 15 historical budgets / 49 chunks. Golden set: {len(queries)} "
        f"queries, relevance annotated per budget. Metric: precision@{FINAL_K}; "
        f"latency = median of {REPEATS} runs, retrieval+rerank only "
        f"(query embedding excluded, mean {statistics.mean(embed_ms):.0f} ms, "
        "shared by all configs).\n"
    )

    # Summary table (the deliverable).
    lines.append("## Comparison\n")
    lines.append("| Config | Search | Rerank | mean precision@5 | mean latency (ms) |")
    lines.append("| --- | --- | --- | --- | --- |")
    summary = {}
    for cfg in CONFIGS:
        mode, rr = CONFIGS[cfg]
        mp = statistics.mean(per[cfg][qid]["p5"] for qid in qids)
        ml = statistics.mean(per[cfg][qid]["lat"] for qid in qids)
        summary[cfg] = (mp, ml)
        lines.append(
            f"| **{cfg}** | {mode} | {'yes' if rr else 'no'} | "
            f"{mp:.3f} | {ml:.1f} |"
        )
    lines.append("")

    # Per-query precision matrix.
    lines.append("## precision@5 per query\n")
    lines.append("| Query | relevant docs | " + " | ".join(CONFIGS) + " |")
    lines.append("| --- | --- | " + " | ".join("---" for _ in CONFIGS) + " |")
    for q in queries:
        qid = q["id"]
        rel = ",".join(map(str, q["relevant_documents"]))
        row = [f"`{qid}`", rel]
        row += [f"{per[cfg][qid]['p5']:.2f}" for cfg in CONFIGS]
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # Diagnostic: retrieved budgets per query (shows the similar-vs-relevant traps).
    lines.append("## Retrieved budgets (document ids) per config\n")
    for q in queries:
        qid = q["id"]
        lines.append(f"- **{qid}** (relevant {q['relevant_documents']}): " + " · ".join(
            f"{cfg}={per[cfg][qid]['docs']}" for cfg in CONFIGS))
    lines.append("")

    report = "\n".join(lines)
    REPORT.write_text(report, encoding="utf-8")
    print(report)
    print(f"\n[written] {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
