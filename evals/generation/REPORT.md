# Session 11 — Advanced RAG: verifiable line-level citation + RAGAS

Curated deliverable. Raw metrics are regenerated into
[`ragas_results.md`](ragas_results.md) by `uv run --group ragas python -m
evals.generation.run_ragas`; the citation demo by `uv run python -m
evals.generation.verify_demo`.

## Context (reconciliation)

This repo reached Session 10 with retrieval only (vector / hybrid / rerank) — the
Session 9 *structured generator* the exercise assumes did not exist here (S9 was a
diagnosis-only pre-work). So Session 11 builds that generator **with line-level
citation from the start**, then adds verification and RAGAS. Corpus is English, so
prompts/estimates are English; the RAGAS judge handles it fine.

## Part 1 — Verifiable line-level citation

- **Schema** (`app/generation/schemas.py`): `SourceReference(chunk_id, document_id,
  evidence)`, `EstimateLineItem(component, hours, rationale, grounded, sources)`,
  `Estimate`. Field types are plain (no constraints) for OpenAI strict structured
  outputs; descriptions steer the model.
- **Attribution prompt + generator** (`app/generation/generator.py`): retrieved
  chunks reach the prompt tagged `[chunk_id=… | document_id=…]`; the model must
  cite those ids per line, copy **verbatim evidence**, and set `grounded=false`
  (hours 0, no sources) when nothing supports a component — never invent hours.
  Generation uses the OpenAI Responses API `client.responses.parse` with
  `text_format=Estimate`.
- **Verification** (`app/generation/citations.py`): `verify_citations(estimate,
  retrieved_chunk_ids, request_id)` walks every line and classifies it
  `grounded_ok` / `dangling` (cited id not in retrieved context) / `insufficient`
  / `integrity_violation`. It also enforces the integrity rule post-generation
  (so a model slip never crashes the strict parse). Logged with structlog,
  correlated by `request_id`.

### Citation verification over the golden set (real run)

| Query | grounded_ok | dangling | insufficient | integrity_viol | ok |
| --- | --- | --- | --- | --- | --- |
| Q1 | 5 | 0 | 3 | 0 | yes |
| Q2 | 3 | 0 | 0 | 0 | yes |
| Q3 | 4 | 0 | 0 | 0 | yes |
| Q4 | 3 | 0 | 2 | 0 | yes |
| Q5 | 7 | 0 | 1 | 0 | yes |

Every grounded line cites at least one **real** retrieved chunk (0 dangling), and
unsupported components (e.g. Q2 fraud checks, Q4 customer tracking) are marked
insufficient rather than filled with invented hours. **Negative control**
(`verify_demo.py`): injecting a fabricated `chunk_id` is immediately flagged as
`dangling` and flips the report to `ok=False` — the check works.

## Part 2 — RAGAS baseline (one run; judge = gpt-4o-mini, embeddings = text-embedding-3-small)

| Query | faithfulness | answer_relevancy | context_precision | context_recall |
| --- | --- | --- | --- | --- |
| Q1 | 0.083 | 0.443 | 0.950 | 0.750 |
| Q2 | 0.667 | 0.523 | 1.000 | 0.500 |
| Q3 | 0.583 | 0.500 | 1.000 | 0.667 |
| Q4 | 0.389 | 0.553 | 1.000 | 0.500 |
| Q5 | 0.846 | 0.381 | 1.000 | 0.857 |
| **average** | **0.514** | **0.480** | **0.990** | **0.655** |

> Ops note: RAGAS' default 16-worker concurrency triggered OpenAI rate-limit
> retries that timed out most jobs (faithfulness / context_precision came back
> NaN). Dropping to `RunConfig(max_workers=2, timeout=600)` produced a clean run
> (0 timeouts). RAGAS metrics also carry judge variance run-to-run (Q1 faithfulness
> moved between runs); this is a single clean baseline, not a point estimate.

## Nota — lo que más chirría de los números

**La citación es sólida pero la fidelidad no.** `context_precision` es casi perfecta
(0.99): la recuperación híbrida+rerank trae contexto relevante, y `verify_citations`
confirma 0 citaciones colgantes. Y sin embargo `faithfulness` es baja y volátil
(media 0.51, **Q1 = 0.08**): el generador cita chunks reales pero sus *rationales* y
horas por línea no quedan del todo entrañados por esos chunks — o sea, **grounded ≠
faithful**: tener una fuente por línea no garantiza que lo que dice la línea salga
literalmente de la fuente. Lo segundo que chirría: `context_recall` cae a 0.50 justo
en Q2 (pagos con tarjeta) y Q4 (last-mile), cuyas referencias incluyen componentes
sin precedente en el corpus (fraud checks, tracking del cliente final) — es un hueco
real de datos, no un fallo de recuperación. Al directo llevo Q1: fidelidad 0.08 con
citación verde es exactamente el caso donde la detección de alucinaciones a nivel de
afirmación (no solo de id) tiene que entrar.
