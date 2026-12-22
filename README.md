# AI Equity Research Analyst

Answers questions about Indian listed companies from their public filings, with every number cited to a document and page.

> **Status:** in development. The database schema and the ingestion code are in place; running it on the first filings, then fact extraction, the agent and evals come next.

**Demo:** TBD

## Architecture

System diagram: TBD. Database: [ER diagram](docs/architecture/schema.md).

## How a question is answered

The design rule: the language model never does arithmetic, and never states a number that is not in the verified database or on a cited page.

- **Numeric questions** (planned): fixed, parameterised SQL queries over verified facts, plus a plain Python calculator.
- **Narrative questions** (planned): keyword and vector search combined, then reranked.
- **Every answer** (planned): checked by a citation verifier before it is shown. No evidence means "not found in filings".

## Results

TBD (measured, not estimated)

## Design decisions

- [0001: Repo tooling](docs/decisions/0001-repo-tooling.md)
- [0002: Embedding model](docs/decisions/0002-embedding-model.md), with [measurements](docs/ablations/0002-embedding-model/README.md)
- [0003: Database schema](docs/decisions/0003-database-schema.md)
- [0004: Filings in the corpus](docs/decisions/0004-data-manifest.md), listed in [data/manifest.csv](data/manifest.csv)
- [0005: Reading scanned pages](docs/decisions/0005-ocr.md) (proposed), with [measurements](docs/ablations/0005-ocr/README.md)

## Run locally

Needs [uv](https://docs.astral.sh/uv/) and Docker with Compose.

```bash
cp .env.example .env            # then replace the placeholder passwords
docker compose up -d --wait     # Postgres + pgvector, MinIO
uv sync
uv run alembic upgrade head     # create the tables
uv run python -m app.db.seed    # load the 20 companies
uv run pytest                   # unit tests, no database needed
uv run pytest tests/integration # needs Postgres and MinIO; uses its own temporary databases
uv run uvicorn app.main:app --reload
curl http://localhost:8000/health
```

Ingestion reads scanned pages with Apple Vision and Tesseract, so it needs macOS and `brew install tesseract`. The API needs neither:

```bash
uv run python -m ingest.enqueue # queue the PDFs in data/raw/ that match data/manifest.csv
uv run python -m ingest.worker  # parse, chunk and embed them; stops when the queue is empty
```

To contribute, also run `uv run pre-commit install`, which turns on the secret scan and lint checks before each commit.

## Limitations

- Only the health endpoint works today.
- Planned v1 scope is 20 Nifty 50 companies over 3 fiscal years.
- Not investment advice: no buy, sell or hold calls and no price targets.

## Roadmap

Ingestion, fact extraction, LLM gateway, tools, agent, API, evals, public demo.

## License

[MIT](LICENSE) for this repository's code. Ingestion uses [PyMuPDF](https://pymupdf.readthedocs.io/), which is licensed under the AGPL (or a commercial licence). It is in the separate `ingest` dependency group, and the deployed API does not include it.
