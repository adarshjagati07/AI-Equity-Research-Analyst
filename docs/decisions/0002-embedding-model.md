# 0002: Embedding model

- **Status:** accepted
- **Date:** 2026-12-22

## Context

Narrative search compares a question's vector with the vectors of filing chunks. Both must come from the same model, so it has to run in two places: on the Mac during ingestion, and on a free cloud host for every question. The planning limit for that host is Render's free tier, with 512 MB RAM and 0.1 CPU. It cannot run Ollama.

The vector length also fixes the size of the `embedding` column, so this decision comes before the schema.

## Choice

Use **`BAAI/bge-small-en-v1.5`** through **`fastembed`** (ONNX, CPU only), with **384 dimensions**.

## Options

| | A. bge-small via fastembed | B. EmbeddingGemma via Ollama | C. Gemini embedding API |
|---|---|---|---|
| Dimensions | 384 | 768 | 128 to 3072; 768 or more recommended |
| RAM on the API host | 220 MB, with our API libraries loaded | does not fit: killed at 512 MB when run through ONNX | almost none |
| One query at 0.1 CPU | about 250 to 300 ms | not measurable | a network call; not measured |
| Quality | measured below | strong published scores for its size | strong published scores; not tested here |
| Cost | free, MIT licence | free, Gemma licence | free tier; paid is $0.15 to $0.20 per million tokens |
| Main risk | weakest model of the three on general benchmarks | no Ollama on the host | quota or outage stops all search; free-tier data may be used to improve Google's products |
| Changing the model | when we choose | when we choose | when Google retires a version |

B fails the memory limit. C is workable, but search would then depend on the same provider as answer generation, so the Ollama fallback would not help when Gemini is down.

## Measurements

### Fit on the host

Docker container limited to 512 MB, one thread, with FastAPI, SQLAlchemy and psycopg loaded.

| Model | Dimensions | RAM | Query at 1 CPU | Query at 0.1 CPU |
|---|---|---|---|---|
| **bge-small-en-v1.5** | 384 | 221 MB | 7 ms | 248 ms |
| granite-embedding-small-english-r2 | 384 | 274 MB | 10 ms | 302 ms |
| bge-base-en-v1.5 | 768 | 396 MB | 26 ms | 899 ms |
| embeddinggemma-300m | 768 | out of memory | - | - |

### Quality on company filings

The test set is 950 questions over 846 unique pages, mostly from US filings with many tables. It comes from three public datasets, in the [FinanceMTEB](https://huggingface.co/FinanceMTEB) versions, which link each question to the page that answers it:

| Dataset | Licence (original source) | Pages used | Questions used |
|---|---|---|---|
| [FinanceBench](https://huggingface.co/datasets/PatronusAI/financebench) | CC BY-NC 4.0 | all 168 | all 150 |
| [TAT-QA](https://github.com/NExTplusplus/TAT-QA) | CC BY 4.0 | all 278 | 400 of 1,668 |
| [FinQA](https://github.com/czyssrs/FinQA) | MIT | 400 of 2,789 | 400 of those answered by the sampled pages |

- Identical pages were merged first, because the source files repeat a page once per question.
- Pages and questions were sampled at random with a fixed seed of 7. All models saw the same set.
- Pages were split into 200-word chunks with a 30-word overlap. A page's score is that of its best chunk, and every page from all three datasets competes in one pool.
- If a question has several correct pages, the best-ranked one counts.

FinanceBench is limited to non-commercial use. This repo publishes only scripts and ranks, not the dataset text.

Scripts, pinned revisions and per-question ranks are in [docs/ablations/0002-embedding-model](../ablations/0002-embedding-model/).

| Model | Recall@5 | Recall@20 | MRR@10 |
|---|---|---|---|
| **bge-small, with query prefix** | 0.601 | 0.779 | 0.476 |
| bge-small, no prefix | 0.592 | 0.759 | 0.461 |
| granite-small | 0.588 | 0.776 | 0.444 |
| bge-base, with query prefix | 0.652 | 0.828 | 0.499 |

## Reasons

- **It fits with room to spare**, which leaves space for the application and possibly a reranker.
- **It is at least as good as Granite on filings.** Granite's model card reports better table retrieval, but here its MRR was 0.033 lower (95% interval 0.010 to 0.056 lower). The recall difference was within noise.
- **bge-base is better but too heavy here.** It gains about 5 points of recall@5 for nearly twice the RAM and about four times the query time. Vector search is only one part of retrieval; keyword search and reranking may close some of that gap, and the retrieval ablation will show whether they do.
- **No quota and no key** for search, in development, CI or the demo.

## Consequences

- The column is `vector(384)`, and every chunk stores its `embedding_model`.
- Questions get the prefix `Represent this sentence for searching relevant passages: `. Chunks do not.
- The model reads at most 512 tokens and silently ignores the rest. The chunker must stay under that limit, with a test.
- Both environments must use the same weights file, not only the same model name. The revision will be pinned, and the file built into the API image rather than downloaded at start-up.
- **Reranking is not decided here.** A small cross-encoder (`ms-marco-MiniLM-L-6-v2`) fits beside bge-small, with a peak of 384 MB. Reranking 20 passages took 1.2 seconds at 1 CPU but 46 and 54 seconds in two runs at 0.1 CPU. That is unusable on Render's free tier, so the reranker or the host needs its own decision.

## Changing the model later

Vectors from different models cannot be compared, so a change means re-embedding every chunk. The text is already stored, so no PDF needs parsing again.

1. Add a second vector column of the new size.
2. Fill it in the background while search keeps using the old one.
3. Compare both on the golden set.
4. Switch queries over, then drop the old column.

On the Mac, bge-small embedded about 11 chunks per second using 3 threads, or roughly 15 minutes per 10,000 chunks.

## Limits of this evidence

- The filings tested are mostly American. Indian terms such as crore, lakh and promoter pledging are not covered.
- The tests ran on ARM. Render's speed may differ.
- Only vector search and one chunk size were tested.

## What would change our mind

- **Planned re-check:** once the filings are collected (M2), re-run this comparison on our own Indian filings, and revisit this decision if bge-base still wins by 3 or more points of recall@5.
- The later retrieval ablation on our own golden set shows recall@5 at least 3 points better with bge-base **after** keyword search and reranking.
- The API moves to a host with 1 GB RAM or more and a faster CPU. bge-base would then be the first alternative to try.
- Filings in Hindi or other Indian languages come into scope. This model is English only.

## Sources

- [bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), [bge-base-en-v1.5](https://huggingface.co/BAAI/bge-base-en-v1.5), [granite-embedding-small-english-r2](https://huggingface.co/ibm-granite/granite-embedding-small-english-r2), [EmbeddingGemma](https://huggingface.co/google/embeddinggemma-300m)
- [fastembed](https://github.com/qdrant/fastembed), version 0.10.0 tested
- Gemini [embeddings](https://ai.google.dev/gemini-api/docs/embeddings) and [pricing](https://ai.google.dev/gemini-api/docs/pricing)
- [Render free tier](https://render.com/docs/free)
- Datasets: linked in the table above
