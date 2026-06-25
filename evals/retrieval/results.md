# Session 10 — Retrieval evaluation (A/B/C/D)

Corpus: 15 historical budgets / 49 chunks. Golden set: 5 queries, relevance annotated per budget. Metric: precision@5; latency = median of 3 runs, retrieval+rerank only (query embedding excluded, mean 633 ms, shared by all configs).

## Comparison

| Config | Search | Rerank | mean precision@5 | mean latency (ms) |
| --- | --- | --- | --- | --- |
| **A** | vector | no | 0.800 | 44.1 |
| **B** | hybrid | no | 0.760 | 47.6 |
| **C** | vector | yes | 0.800 | 266.9 |
| **D** | hybrid | yes | 0.800 | 282.1 |

## precision@5 per query

| Query | relevant docs | A | B | C | D |
| --- | --- | --- | --- | --- | --- |
| `Q1` | 2,6 | 1.00 | 0.80 | 1.00 | 1.00 |
| `Q2` | 5 | 0.60 | 0.60 | 0.60 | 0.60 |
| `Q3` | 3 | 0.80 | 0.80 | 0.80 | 0.80 |
| `Q4` | 8 | 0.60 | 0.60 | 0.60 | 0.60 |
| `Q5` | 4,10,15 | 1.00 | 1.00 | 1.00 | 1.00 |

## Retrieved budgets (document ids) per config

- **Q1** (relevant [2, 6]): A=[2, 2, 2, 2, 6] · B=[2, 2, 2, 6, 13] · C=[2, 2, 2, 6, 2] · D=[2, 2, 2, 6, 2]
- **Q2** (relevant [5]): A=[5, 5, 5, 1, 1] · B=[5, 5, 5, 6, 1] · C=[5, 5, 5, 8, 15] · D=[5, 5, 5, 8, 15]
- **Q3** (relevant [3]): A=[3, 3, 3, 3, 9] · B=[3, 3, 3, 3, 9] · C=[3, 3, 3, 3, 9] · D=[3, 3, 3, 3, 9]
- **Q4** (relevant [8]): A=[8, 8, 8, 6, 6] · B=[8, 8, 8, 6, 6] · C=[8, 8, 8, 4, 6] · D=[8, 8, 8, 4, 6]
- **Q5** (relevant [4, 10, 15]): A=[4, 10, 4, 4, 10] · B=[4, 4, 10, 4, 10] · C=[4, 10, 4, 4, 10] · D=[4, 10, 4, 4, 10]
