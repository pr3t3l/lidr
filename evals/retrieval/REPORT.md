# Session 10 — Advanced retrieval: hybrid search + reranking

Curated deliverable. The raw, reproducible numbers are regenerated into
[`results.md`](results.md) by `uv run python -m evals.retrieval.run_eval`.

## What was built (on top of the Session 08 vector search)

- **Full-text branch** — migration `0002` adds a `STORED GENERATED` `content_tsv`
  column to `chunks` (`to_tsvector('english', content)`) + a GIN index
  (`app/db/models.py`, `alembic/versions/0002_chunks_fulltext.py`). The lexical
  query (`app/retrieval/searchers.py`) sanitizes/stems the text with
  `plainto_tsquery` and rewrites its AND operators to OR, so the branch favors
  recall and leaves precision to fusion + reranking.
- **RRF fusion** — `app/retrieval/fusion.py` combines the dense and lexical
  rankings by rank position only (`1/(k+rank)`, `k=60`), avoiding any comparison
  between the incompatible cosine-distance and `ts_rank` scales.
- **Cross-encoder reranker** — `app/retrieval/reranker.py` wraps
  `cross-encoder/ms-marco-MiniLM-L-6-v2` (lazy torch import). Recall-then-rerank:
  recall top-50, re-score the 50 (query, content) pairs, keep top-5.
- **One switch for the 4 configs** — `POST /search` gains `mode` (`vector`|`hybrid`)
  and `rerank` (bool); `app/retrieval/service.py` orchestrates. The eval harness
  drives all four reproducibly.

### Deliberate decisions
- **`english` text-search config**, not Spanish. The exercise's reference corpus
  is Spanish; *this* project's corpus is English (`data/budgets_sample.json`), so
  the configuration must match the corpus language — `spanish` would stem English
  tokens wrongly and hurt recall.
- **Lexical branch = OR of stemmed lexemes** (recall-oriented), `NULLIF`-guarded
  against all-stop-word queries.
- **RRF k = 60** (original-paper default), exposed as a parameter.
- **Recall 50 → rerank 5**; reranking toggable via the `rerank` flag (no code edit).
- **Latency methodology**: each query embedded once and the vector reused across
  configs (the embedding call is config-invariant, ~630 ms, OpenAI); reported
  latency is retrieval+rerank only, median of 3 runs. precision@5 is deterministic.

## Results

precision@5 = fraction of the 5 returned chunks whose budget is hand-annotated
relevant. Golden set: 5 project descriptions, relevance at the budget level
(`golden_set.json`), with deliberate "similar-but-not-relevant" traps.

| Config | Search | Rerank | mean precision@5 | mean latency (ms, retrieval+rerank) |
| --- | --- | --- | --- | --- |
| **A** | vector | no  | **0.80** | **44** |
| **B** | hybrid | no  | 0.76 | 48 |
| **C** | vector | yes | 0.80 | 267 |
| **D** | hybrid | yes | 0.80 | 282 |

End-to-end latency adds the shared query-embedding call (~630 ms), which dominates:
real per-query latency is ≈ 680 ms (A/B) vs ≈ 900 ms (C/D).

### precision@5 per query

| Query | relevant | A | B | C | D | ceiling* |
| --- | --- | --- | --- | --- | --- | --- |
| Q1 online store | 2,6 | 1.00 | 0.80 | 1.00 | 1.00 | 1.00 |
| Q2 card payments | 5 | 0.60 | 0.60 | 0.60 | 0.60 | 0.60 |
| Q3 EHR / records | 3 | 0.80 | 0.80 | 0.80 | 0.80 | 0.80 |
| Q4 last-mile | 8 | 0.60 | 0.60 | 0.60 | 0.60 | 0.60 |
| Q5 industrial telemetry | 4,10,15 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

*ceiling = max achievable precision@5 given the relevant budget(s) only have
3–4 chunks each: for Q2/Q3/Q4 a single relevant budget caps precision@5 at
3–4 / 5, and every config already hits that ceiling.

### What actually happened (from the per-config retrieved budgets)
- **Q1 — hybrid hurt.** Vector returns budgets `{2,6}` (1.00). Hybrid pulls
  budget 13 (warehouse management) into the top-5 — its content matches
  "inventory / orders / manage" lexically — and RRF promotes it, dropping
  precision to 0.80. Reranking demotes it again (D back to 1.00).
- **Q2 — rerank works but the metric can't show it.** Vector ranks the relevant
  card-payment budget (5) at 1–3 and the *banking-API* trap (1) at 4–5. The
  cross-encoder pushes the banking trap out of the top-5 — a real qualitative
  win — but precision is already at its 0.60 ceiling, so the number doesn't move.
- **Q3/Q4 — already at ceiling for every config.** The relevant budget's chunks
  fill ranks 1–4 / 1–3; the lone tail slot is irrelevant in all configs.
- **Q5 — easy.** Three industrial budgets dominate; all configs score 1.00.

## Conclusions

**For this corpus and use-case I would ship Config A (vector, no rerank).** It has
the best mean precision@5 (0.80) at the lowest latency (~44 ms retrieval; ~680 ms
end-to-end, embedding-dominated). Hybrid (B) *lowered* precision because the
lexical branch injects keyword-matched-but-irrelevant budgets (warehouse for an
e-commerce query) that RRF promotes; on a small, well-separated corpus the dense
branch alone is already cleaner. Reranking (C/D) added ~220 ms — roughly **6×** the
retrieval cost and ~30% on top of the end-to-end query — for **no** precision gain:
vector retrieval already places the correct budget's chunks at the top, and the
single-relevant-budget queries are capped, leaving the cross-encoder no headroom;
its only measurable effect was repairing hybrid's self-inflicted Q1 noise.

**Does the reranking relevance gain justify its latency here? No.** Reranking earns
its cost when the recall set is noisier and larger than this one — more chunks per
topic, lexically-distant paraphrases, weaker domain separation — so that the
cross-encoder can reorder genuine relevant items the bi-encoder misranks. This
49-chunk corpus of cleanly-separated sectors is the opposite case. Two caveats keep
this from being a blanket "reranking is useless": (1) precision@5 is the wrong lens
when relevant budgets have <5 chunks — a rank-sensitive metric (or budget-level
recall) would credit the trap-demotion reranking demonstrably does in Q2; (2) if we
ship hybrid for recall reasons, reranking becomes worth its latency precisely to
clean up the lexical noise it introduces. The honest takeaway: **measure per corpus
— here, dense-only wins, and the cross-encoder is a tool to hold for when the data
gets messier.**
