# 0003: Database schema

- **Status:** accepted
- **Date:** 2026-12-22

## Context

Every number in an answer must come from verified data and be traceable to a document and page. Mistakes such as mixing fiscal years, mixing consolidated with standalone figures, or citing a page that does not exist should be impossible to store, not merely avoided in code.

The [ER diagram](../architecture/schema.md) shows the tables. This record covers the choices behind them.

## Choices

### Rules live in the database

Foreign keys, unique indexes and CHECK constraints enforce the rules, and integration tests prove that bad rows are refused.

- A fact must cite a page that exists, in a filing of the same company.
- Only one live value is allowed per company, metric, fiscal year, period and basis.
- A chunk's `embedding` and `embedding_model` are both set or both empty.
- An answer has claims and citations, or it is a refusal. This backs up the citation verifier; it does not replace it.

Fixed lists such as `period` are text with a CHECK rather than Postgres enums, because removing or renaming an enum value needs more work in a migration.

### Fiscal year and periods

- **`fiscal_year` is the year in which the fiscal year ends.** FY25 is stored as 2025 and runs from 1 April 2024 to 31 March 2025.
- `period` is one of FY, Q1, Q2, Q3, Q4, H1 or 9M. Indian results also print half-year and nine-month totals, which must not be mistaken for a quarter.
- `period_start` and `period_end` are stored too, and a CHECK requires them to match the label:

| Period, FY25 | Start | End |
|---|---|---|
| Q1 | 2024-04-01 | 2024-06-30 |
| Q2 | 2024-07-01 | 2024-09-30 |
| Q3 | 2024-10-01 | 2024-12-31 |
| Q4 | 2025-01-01 | 2025-03-31 |
| H1 | 2024-04-01 | 2024-09-30 |
| 9M | 2024-04-01 | 2024-12-31 |
| FY | 2024-04-01 | 2025-03-31 |

Generated columns would be shorter, but the CHECK catches more. The extractor should read the dates from the table header and derive the label separately, so a mismatch shows that the wrong column was read.

Balance sheet items are amounts on one day, `period_end`; income and cash flow items cover the whole period. `metrics.is_point_in_time` records which kind a metric is, and has no default, so whoever adds a metric must decide. Code can then avoid mistakes such as adding up four quarters of total assets.

So that a date has only one label, point-in-time metrics will use FY for 31 March and Q1, Q2 or Q3 for the other quarter ends. The extractor (M4) must apply this using the flag. The schema does not enforce it, because a CHECK on `financial_facts` cannot read another table.

### Values

- `NUMERIC`, never floating point.
- Rupee amounts are stored in crore and everything else unscaled. A CHECK ties `scale` to `unit`.
- `original_value` and `original_unit` keep the number as printed, for example 4,879,700 "₹ in lakhs".
- Only rupee amounts are accepted. Dollar figures, which some IT companies also publish, are refused.

### Restatements

The latest filing wins. The old row stays and points to its replacement through `superseded_by`. In one transaction, the writer marks the old row first and then inserts the new one. The foreign key is checked at commit to allow that order, and fact IDs are UUIDs so that the new ID is known in advance.

### Metrics

Each fact points to a row in a small `metrics` table. Without it, a misspelt metric name would be saved and then silently missing from answers. `metric_aliases` maps printed names to metrics, separately for banks and other companies.

### Version stamps

| Column | `financial_facts` | `answers` |
|---|---|---|
| `parser_version` | required | required |
| `extraction_run_id` | required | required |
| `prompt_version` | with `model_name`, or neither | required |
| `model_name` | with `prompt_version`, or neither | required |
| `embedding_model` | not used; stored on `chunks` | required |

- On a fact, the prompt and model are empty when rules read the table without an LLM.
- An answer can use facts from several extraction runs. Its stamps record the versions in force when it was written, and each cited fact keeps its own.

### Job queue

`run_after` has two uses: the time of the next retry while a job is queued, and the end of the worker's lease while it is running. If a worker is killed, its lease passes and the job becomes due again. `attempts` is saved when the job is claimed, so a file that crashes the worker cannot be retried forever. The worker itself comes in M3.

### Synchronous SQLAlchemy with psycopg 3

- The ingestion worker handles one job at a time, so async gains nothing there.
- FastAPI runs ordinary `def` endpoints in a thread pool, which is enough for a demo with a rate limit. Most of an answer's time will be spent waiting for the model, not the database.
- One style serves the API, workers, migrations and tests, and there is no risk of a blocking call stalling the event loop, as long as endpoints that use the database are `def` and not `async def`.
- psycopg 3 supports both styles, so moving the API to async later would not change the driver.

An endpoint must not hold a database connection while it waits for the model.

The engine is created on first use. Importing the app, running unit tests and calling `/health` need no database.

## Storage on Neon

The free plan allows [1 GB per project](https://neon.com/docs/introduction/plans) (checked 2026-12-22). Above that, writes fail but data stays readable.

**Measured:** Reliance's [FY25 annual report](https://www.ril.com/ar2024-25/pdf/RIL-Integrated-Annual-Report-2024-25.pdf) in Postgres 17 with pgvector 0.8.7, using [estimate_storage.py](../../scripts/estimate_storage.py). It has 146 pages, most of them double-page spreads, with 989 words per page and 898 chunks of 200 words. Sizes include primary key and unique indexes.

**Estimated:** the total for 160 filings, assuming 60 annual reports and 100 shorter documents.

- *Expected:* annual reports as long as Reliance's, other documents 15,000 words each. About 10 million words and 63,000 chunks.
- *High:* twice as many words in every document.

| Layout | Measured, per page | Expected, 160 filings | High, 160 filings |
|---|---|---|---|
| **Chunk text + `vector(384)`** (built now) | 22.1 KB | 220 MB | 440 MB |
| Chunk text + `halfvec(384)` | 17.6 KB | 180 MB | 350 MB |
| Offsets + `vector(384)` | 15.2 KB | 150 MB | 310 MB |
| Offsets + `halfvec(384)` | 10.8 KB | 110 MB | 220 MB |

The simple layout fits even in the high case. These totals leave out facts, answers and eval rows, which should be small, and a vector index, which would hold roughly another copy of every vector (about 100 MB expected). Changing the embedding model adds a second vector column for a while, also about 100 MB.

### Options for M3, not implemented

1. **Chunks as offsets.** Store the start and end position of a chunk in `pages.text` instead of a copy of the text. It saves about 30% and a chunk can never differ from its page. In return, every read needs a join, and chunks cannot carry added text such as a section heading.
2. **`halfvec(384)`.** Store each number in 2 bytes instead of 4. It saves about 20%. The rounding should barely affect ranking, but that must be measured with the retrieval ablation before switching.

Decide in M3, using the real page counts from M2. If the expected total stays under about half the limit, keep the simple layout.

### Decided in M3: keep the simple layout

**Measured** on 2026-12-23 after ingesting the 32 pilot filings (4,937 pages, 11,924 chunks of up to 400 tokens; 11,889 after a later parser fix): `pages` and `chunks` take 45 MB with their indexes. The pilot has 12 annual reports and 20 shorter documents, a fifth of the planned 60 and 100, so 160 filings should need about **230 MB**, plus about 100 MB if M6 adds a vector index. That is under half the limit. Other companies' reports may be longer or shorter. Ingesting everything again leaves the old rows' space behind for a while: the same data then took 60 MB.

## Left out on purpose

- **Vector index.** An exact scan over about 63,000 vectors may be fast enough. M6 will measure it before adding an index.
- **Keyword search column.** The BM25 method is decided in M6.
- **v1.5 tables** and seed data.

## Consequences

- A new metric, period or document type needs a migration or a new `metrics` row before data can use it. This is deliberate.
- Writers must handle refusals from the database. In M4, a refused fact goes to `review_queue`.
- Alembic does not compare CHECK constraints, so a test compares the migrated database with one built from the models.

## What would change our mind

- The M2 page counts put the estimate above 500 MB: use one of the two options above.
- Many simultaneous users wait on the thread pool: move the API to async.
- Filings that report only in dollars come into scope: add a currency column.
