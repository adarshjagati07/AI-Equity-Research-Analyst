# Embedding model comparison

Evidence for [ADR 0002](../../decisions/0002-embedding-model.md). Measured on 2026-12-21 and 2026-12-22 on a MacBook Air M5 (ARM), with fastembed 0.10.0.

## Retrieval quality

950 questions over 846 filing pages (2,663 chunks). The ADR describes the datasets, their licences and how the questions were chosen.

| Model | Set | Questions | Recall@5 | Recall@20 | MRR@10 |
|---|---|---|---|---|---|
| **bge-small-en-v1.5, query prefix** | all | 950 | 0.601 | 0.779 | 0.476 |
| | FinanceBench | 150 | 0.680 | 0.847 | 0.529 |
| | TAT-QA | 400 | 0.557 | 0.730 | 0.433 |
| | FinQA | 400 | 0.615 | 0.802 | 0.500 |
| bge-small-en-v1.5, no prefix | all | 950 | 0.592 | 0.759 | 0.461 |
| granite-embedding-small-english-r2 | all | 950 | 0.588 | 0.776 | 0.444 |
| | FinanceBench | 150 | 0.667 | 0.873 | 0.495 |
| | TAT-QA | 400 | 0.532 | 0.725 | 0.395 |
| | FinQA | 400 | 0.615 | 0.790 | 0.473 |
| bge-base-en-v1.5, query prefix | all | 950 | 0.652 | 0.828 | 0.499 |
| | FinanceBench | 150 | 0.747 | 0.893 | 0.562 |
| | TAT-QA | 400 | 0.580 | 0.777 | 0.429 |
| | FinQA | 400 | 0.688 | 0.855 | 0.545 |
| bge-base-en-v1.5, no prefix | all | 950 | 0.622 | 0.808 | 0.475 |

Difference from bge-small with prefix, with a 95% bootstrap interval:

| Model | Recall@5 | MRR@10 |
|---|---|---|
| granite-small | -0.013 [-0.041, +0.016] | -0.033 [-0.056, -0.010] |
| bge-base | +0.051 [+0.024, +0.075] | +0.023 [+0.003, +0.042] |

## Fit on a 512 MB host

One thread, no swap, with FastAPI, SQLAlchemy and psycopg loaded.

| Model | RAM | Query, 1 CPU | Query, 0.1 CPU | Start-up, 0.1 CPU | Peak RAM with reranker |
|---|---|---|---|---|---|
| **bge-small** | 221 MB | 7 ms | 248 ms | 9 s | 384 MB |
| granite-small | 274 MB | 10 ms | 302 ms | 11 s | 411 MB |
| bge-base | 396 MB | 26 ms | 899 ms | 12 s | 551 MB, at the limit |
| embeddinggemma-300m | killed: out of memory | - | - | - | - |

- Query times are the median of six queries after the first one.
- Start-up is library imports plus model loading.
- Peak RAM counts shared file pages, so it can read slightly above the container limit.
- Reranking 20 passages with `ms-marco-MiniLM-L-6-v2` took 1.2 s at 1 CPU and 46 s at 0.1 CPU.
- An earlier run of the same tests gave 252 to 304 ms (bge-small), 250 ms (granite), 1,104 ms (bge-base) and 54 s (reranking) at 0.1 CPU. Treat the 0.1 CPU times as approximate.

## Run it again

Model and dataset revisions are pinned in `sources.py`. Downloads go to `evals/cache/`, which is gitignored.

```bash
cd docs/ablations/0002-embedding-model
uv run compare.py                                        # tables from saved ranks, 1 second
uv run quality.py BAAI/bge-small-en-v1.5                 # recompute ranks, 4 to 8 minutes per model
./host_fit.sh 0.1 BAAI/bge-small-en-v1.5 --rerank        # needs Docker
```

`ranks/` holds, for each question, the dataset name and the rank of the correct page. A second full run gave the same ranks, except one question out of 950 in one of the five result files.

The datasets are not included here. FinanceBench is licensed for non-commercial use only.
