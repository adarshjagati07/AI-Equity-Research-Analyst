# Database schema

One Postgres database holds everything. The tables are defined in [models.py](../../app/db/models.py) and created by [Alembic migrations](../../db/migrations/versions/). [ADR 0003](../decisions/0003-database-schema.md) explains the choices.

The diagram shows keys and the columns that matter most, not every column.

```mermaid
erDiagram
    companies ||--o{ company_aliases : "also known as"
    companies ||--o{ documents : files
    documents ||--o{ pages : contains
    documents ||--o{ jobs : "processed by"
    pages ||--o{ chunks : "split into"
    pages ||--o{ financial_facts : "cited by"
    pages ||--o{ review_queue : "failed checks"
    metrics ||--o{ metric_aliases : "printed as"
    metrics ||--o{ financial_facts : measures
    financial_facts |o--o{ financial_facts : "superseded by"
    queries ||--o{ answers : "answered by"
    eval_runs ||--o{ eval_results : contains
    answers |o--o{ eval_results : "scored in"

    companies {
        int id PK
        text ticker UK
        text name
        bool is_bank
    }
    company_aliases {
        int id PK
        int company_id FK
        text alias UK "ignores case"
    }
    documents {
        int id PK
        int company_id FK
        text doc_type
        int fiscal_year "FY25 = 2025"
        text period
        date published_on
        text content_hash UK "SHA-256"
    }
    pages {
        int document_id PK, FK
        int page_number PK
        text text
        text text_method "embedded, repaired, ocr or none"
        text_array issues
        int unreadable_numbers
        text ocr_engine
        text parser_version
    }
    chunks {
        bigint id PK
        int document_id FK
        int page_number FK
        int chunk_index
        text text
        vector embedding "384 dimensions"
        text embedding_model
    }
    metrics {
        text name PK
        text label
        bool is_point_in_time
    }
    metric_aliases {
        int id PK
        text metric FK
        text alias UK "with is_bank, ignores case"
        bool is_bank UK
    }
    financial_facts {
        uuid id PK
        int company_id FK
        text metric FK
        int fiscal_year
        text period
        date period_start
        date period_end
        text basis "consolidated or standalone"
        numeric value
        text unit
        text scale
        numeric original_value
        text original_unit
        int document_id FK
        int page_number FK
        uuid superseded_by FK
        text parser_version
        uuid extraction_run_id
        text prompt_version
        text model_name
    }
    review_queue {
        int id PK
        int document_id FK
        int page_number FK
        jsonb candidate
        text reason
        text status
    }
    jobs {
        int id PK
        int document_id FK
        text status
        int attempts
        timestamptz run_after
        text last_error
    }
    queries {
        uuid id PK
        text question
    }
    answers {
        uuid id PK
        uuid query_id FK
        bool refused
        jsonb claims
        jsonb citations
        text trace_id
        text parser_version
        uuid extraction_run_id
        text prompt_version
        text model_name
        text embedding_model
    }
    eval_runs {
        int id PK
        text git_commit
        text subset
        jsonb config
        jsonb metrics
        timestamptz finished_at
    }
    eval_results {
        int eval_run_id PK, FK
        text question_id PK
        uuid answer_id FK
        jsonb scores
        text failure_tag
    }
```

## How to read it

- **Filing to text:** a document has pages, and a page has chunks. A chunk never crosses a page, so every citation maps to one page.
- **How a page was read:** `text_method` says where the text came from. Numbers on `ocr` and `repaired` pages are unverified until a table sum or another filing confirms them ([ADR 0005](../decisions/0005-ocr.md)).
- **Filing to numbers:** a table row becomes a row in `financial_facts` if it passes validation, or in `review_queue` if it does not. Answers use only `financial_facts`.
- **Current value:** the row whose `superseded_by` is null. The database allows only one per company, metric, period and basis.
- **Question to answer:** citations are stored as JSON with the answer. They are checked by the citation verifier, not by a foreign key.
