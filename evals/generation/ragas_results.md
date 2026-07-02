# Session 11 — RAGAS metrics (generation quality baseline)

Pipeline: hybrid+rerank retrieval (k=8) -> gpt-4o-mini generator (Responses API, line-level citation). Judge: gpt-4o-mini; embeddings: text-embedding-3-small. 5 golden queries + average.

| Query | faithfulness | answer_relevancy | context_precision | context_recall |
| --- | --- | --- | --- | --- |
| Q1 | 0.083 | 0.443 | 0.950 | 0.750 |
| Q2 | 0.667 | 0.523 | 1.000 | 0.500 |
| Q3 | 0.583 | 0.500 | 1.000 | 0.667 |
| Q4 | 0.389 | 0.553 | 1.000 | 0.500 |
| Q5 | 0.846 | 0.381 | 1.000 | 0.857 |
| **average** | **0.514** | **0.480** | **0.990** | **0.655** |

## Citation verification per query

| Query | grounded_ok | dangling | insufficient | integrity_viol | ok |
| --- | --- | --- | --- | --- | --- |
| Q1 | 5 | 0 | 3 | 0 | yes |
| Q2 | 3 | 0 | 0 | 0 | yes |
| Q3 | 4 | 0 | 0 | 0 | yes |
| Q4 | 3 | 0 | 2 | 0 | yes |
| Q5 | 7 | 0 | 1 | 0 | yes |
