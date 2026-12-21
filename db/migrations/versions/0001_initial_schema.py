"""initial schema"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "companies",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("is_bank", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
        sa.UniqueConstraint("ticker", name=op.f("uq_companies_ticker")),
    )
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("git_commit", sa.Text(), nullable=False),
        sa.Column("subset", sa.Text(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "metrics", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_eval_runs")),
    )
    op.create_table(
        "metrics",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("is_point_in_time", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_metrics")),
    )
    op.create_table(
        "queries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_queries")),
    )
    op.create_table(
        "answers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("query_id", sa.Uuid(), nullable=False),
        sa.Column("refused", sa.Boolean(), nullable=False),
        sa.Column("claims", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "refused OR (jsonb_array_length(claims) > 0 AND jsonb_array_length(citations) > 0)",
            name=op.f("ck_answers_cited_or_refused"),
        ),
        sa.ForeignKeyConstraint(
            ["query_id"], ["queries.id"], name=op.f("fk_answers_query_id_queries")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_answers")),
    )
    op.create_table(
        "company_aliases",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name=op.f("fk_company_aliases_company_id_companies")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_aliases")),
    )
    op.create_index(
        "uq_company_aliases_lower_alias",
        "company_aliases",
        [sa.literal_column("lower(alias)")],
        unique=True,
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("published_on", sa.Date(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_documents_content_hash_sha256")
        ),
        sa.CheckConstraint(
            "doc_type IN ('annual_report', 'quarterly_results', "
            "'investor_presentation', 'concall_transcript')",
            name=op.f("ck_documents_doc_type"),
        ),
        sa.CheckConstraint(
            "period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4', 'H1', '9M')", name=op.f("ck_documents_period")
        ),
        sa.CheckConstraint(
            "fiscal_year BETWEEN 2000 AND 2100", name=op.f("ck_documents_fiscal_year")
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name=op.f("fk_documents_company_id_companies")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("content_hash", name=op.f("uq_documents_content_hash")),
        sa.UniqueConstraint("id", "company_id", name=op.f("uq_documents_id_company_id")),
    )
    op.create_table(
        "metric_aliases",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("is_bank", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["metric"], ["metrics.name"], name=op.f("fk_metric_aliases_metric_metrics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_metric_aliases")),
    )
    op.create_index(
        "uq_metric_aliases_lower_alias_is_bank",
        "metric_aliases",
        [sa.literal_column("lower(alias)"), "is_bank"],
        unique=True,
    )
    op.create_table(
        "eval_results",
        sa.Column("eval_run_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Text(), nullable=False),
        sa.Column("answer_id", sa.Uuid(), nullable=True),
        sa.Column("scores", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("failure_tag", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "failure_tag IN ('retrieval_miss', 'extraction_error', 'wrong_route', "
            "'unit_error', 'unsupported_claim', 'false_refusal')",
            name=op.f("ck_eval_results_failure_tag"),
        ),
        sa.ForeignKeyConstraint(
            ["answer_id"], ["answers.id"], name=op.f("fk_eval_results_answer_id_answers")
        ),
        sa.ForeignKeyConstraint(
            ["eval_run_id"], ["eval_runs.id"], name=op.f("fk_eval_results_eval_run_id_eval_runs")
        ),
        sa.PrimaryKeyConstraint("eval_run_id", "question_id", name=op.f("pk_eval_results")),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "run_after", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'dead')", name=op.f("ck_jobs_status")
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_jobs_attempts")),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_jobs_document_id_documents")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "uq_jobs_active_document",
        "jobs",
        ["document_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_table(
        "pages",
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint("page_number >= 1", name=op.f("ck_pages_page_number")),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_pages_document_id_documents")
        ),
        sa.PrimaryKeyConstraint("document_id", "page_number", name=op.f("pk_pages")),
    )
    op.create_table(
        "chunks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=True),
        sa.Column("embedding_model", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(embedding IS NULL) = (embedding_model IS NULL)",
            name=op.f("ck_chunks_embedding_has_model"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "page_number"],
            ["pages.document_id", "pages.page_number"],
            name=op.f("fk_chunks_document_id_pages"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
        sa.UniqueConstraint(
            "document_id",
            "page_number",
            "chunk_index",
            name=op.f("uq_chunks_document_id_page_number_chunk_index"),
        ),
    )
    op.create_table(
        "financial_facts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("basis", sa.Text(), nullable=False),
        sa.Column("value", sa.Numeric(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("scale", sa.Text(), nullable=False),
        sa.Column("original_value", sa.Numeric(), nullable=False),
        sa.Column("original_unit", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("superseded_by", sa.Uuid(), nullable=True),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("model_name", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            """
            period_start = CASE period
                WHEN 'Q2' THEN make_date(fiscal_year - 1, 7, 1)
                WHEN 'Q3' THEN make_date(fiscal_year - 1, 10, 1)
                WHEN 'Q4' THEN make_date(fiscal_year, 1, 1)
                ELSE make_date(fiscal_year - 1, 4, 1)
            END
            AND period_end = CASE period
                WHEN 'Q1' THEN make_date(fiscal_year - 1, 6, 30)
                WHEN 'Q2' THEN make_date(fiscal_year - 1, 9, 30)
                WHEN 'H1' THEN make_date(fiscal_year - 1, 9, 30)
                WHEN 'Q3' THEN make_date(fiscal_year - 1, 12, 31)
                WHEN '9M' THEN make_date(fiscal_year - 1, 12, 31)
                ELSE make_date(fiscal_year, 3, 31)
            END
            """,
            name=op.f("ck_financial_facts_period_dates"),
        ),
        sa.CheckConstraint(
            "basis IN ('consolidated', 'standalone')", name=op.f("ck_financial_facts_basis")
        ),
        sa.CheckConstraint(
            "period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4', 'H1', '9M')",
            name=op.f("ck_financial_facts_period"),
        ),
        sa.CheckConstraint(
            "scale = CASE unit WHEN 'inr' THEN 'crore' ELSE 'one' END",
            name=op.f("ck_financial_facts_scale"),
        ),
        sa.CheckConstraint(
            "unit IN ('inr', 'inr_per_share', 'percent', 'ratio', 'count')",
            name=op.f("ck_financial_facts_unit"),
        ),
        sa.CheckConstraint(
            "value NOT IN ('NaN', 'Infinity', '-Infinity')",
            name=op.f("ck_financial_facts_value_is_a_number"),
        ),
        sa.CheckConstraint(
            "(prompt_version IS NULL) = (model_name IS NULL)",
            name=op.f("ck_financial_facts_prompt_has_model"),
        ),
        sa.CheckConstraint(
            "fiscal_year BETWEEN 2000 AND 2100", name=op.f("ck_financial_facts_fiscal_year")
        ),
        sa.CheckConstraint(
            "superseded_by <> id", name=op.f("ck_financial_facts_not_superseded_by_itself")
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "company_id"],
            ["documents.id", "documents.company_id"],
            name="fk_financial_facts_document_company",
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "page_number"],
            ["pages.document_id", "pages.page_number"],
            name=op.f("fk_financial_facts_document_id_pages"),
        ),
        sa.ForeignKeyConstraint(
            ["metric"], ["metrics.name"], name=op.f("fk_financial_facts_metric_metrics")
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by"],
            ["financial_facts.id"],
            name=op.f("fk_financial_facts_superseded_by_financial_facts"),
            initially="DEFERRED",
            deferrable=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_financial_facts")),
    )
    op.create_index(
        "uq_financial_facts_live",
        "financial_facts",
        ["company_id", "metric", "fiscal_year", "period", "basis"],
        unique=True,
        postgresql_where=sa.text("superseded_by IS NULL"),
    )
    op.create_table(
        "review_queue",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("candidate", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name=op.f("ck_review_queue_status")
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "page_number"],
            ["pages.document_id", "pages.page_number"],
            name=op.f("fk_review_queue_document_id_pages"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_queue")),
    )


def downgrade() -> None:
    op.drop_table("review_queue")
    op.drop_index(
        "uq_financial_facts_live",
        table_name="financial_facts",
        postgresql_where=sa.text("superseded_by IS NULL"),
    )
    op.drop_table("financial_facts")
    op.drop_table("chunks")
    op.drop_table("pages")
    op.drop_index(
        "uq_jobs_active_document",
        table_name="jobs",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_table("jobs")
    op.drop_table("eval_results")
    op.drop_index("uq_metric_aliases_lower_alias_is_bank", table_name="metric_aliases")
    op.drop_table("metric_aliases")
    op.drop_table("documents")
    op.drop_index("uq_company_aliases_lower_alias", table_name="company_aliases")
    op.drop_table("company_aliases")
    op.drop_table("answers")
    op.drop_table("queries")
    op.drop_table("metrics")
    op.drop_table("eval_runs")
    op.drop_table("companies")
    op.execute("DROP EXTENSION IF EXISTS vector")
