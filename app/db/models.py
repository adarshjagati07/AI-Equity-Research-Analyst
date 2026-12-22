"""Database tables. docs/architecture/schema.md has the diagram, ADR 0003 the reasons."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 384  # bge-small-en-v1.5, ADR 0002

PERIOD_CHECK = "period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4', 'H1', '9M')"
# Also catches a two-digit year (25) and a joined one (202425).
FISCAL_YEAR_CHECK = "fiscal_year BETWEEN 2000 AND 2100"


class Base(DeclarativeBase):
    # Fixed names, so a later migration can refer to a constraint by name.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        Decimal: Numeric,  # exact, never a float
        dict[str, Any]: JSONB,
        list[dict[str, Any]]: JSONB,
        list[str]: ARRAY(Text),
    }


# --- Companies ---


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    ticker: Mapped[str] = mapped_column(unique=True)  # NSE symbol
    name: Mapped[str]
    is_bank: Mapped[bool]  # banks have their own metric mapping and validators


class CompanyAlias(Base):
    __tablename__ = "company_aliases"
    # Case-insensitive: "HDFC bank" and "HDFC Bank" must not point to two companies.
    __table_args__ = (Index("uq_company_aliases_lower_alias", text("lower(alias)"), unique=True),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    alias: Mapped[str]


# --- Filings ---


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "doc_type IN ('annual_report', 'quarterly_results', "
            "'investor_presentation', 'concall_transcript')",
            name="doc_type",
        ),
        CheckConstraint(FISCAL_YEAR_CHECK, name="fiscal_year"),
        CheckConstraint(PERIOD_CHECK, name="period"),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="content_hash_sha256"),
        # Target of the composite foreign key in financial_facts.
        UniqueConstraint("id", "company_id"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    doc_type: Mapped[str]
    fiscal_year: Mapped[int]  # the year it ends in: FY25 = 2025
    period: Mapped[str]
    published_on: Mapped[date | None]  # decides which filing is latest for restatements
    source_url: Mapped[str]
    content_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="page_number"),
        CheckConstraint(
            "text_method IN ('embedded', 'repaired', 'ocr', 'none')", name="text_method"
        ),
        CheckConstraint(
            "issues <@ ARRAY['no_text', 'ocr_layer', 'garbled_digits', 'broken_spacing', "
            "'malformed_number', 'blank']",
            name="issues",
        ),
        CheckConstraint("unreadable_numbers >= 0", name="unreadable_numbers"),
        CheckConstraint(
            "(ocr_engine IS NOT NULL) = (text_method IN ('ocr', 'repaired'))",
            name="ocr_has_engine",
        ),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), primary_key=True)
    # Position in the PDF, not the number printed on the page: it is what a link can open.
    page_number: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    # Numbers on 'ocr' and 'repaired' pages are unverified until M4 confirms them (ADR 0005).
    text_method: Mapped[str]
    issues: Mapped[list[str]]  # what was wrong with the PDF's own text
    unreadable_numbers: Mapped[int]  # how many were replaced by "[unreadable]"
    ocr_engine: Mapped[str | None]
    parser_version: Mapped[str]


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "page_number"], ["pages.document_id", "pages.page_number"]
        ),
        UniqueConstraint("document_id", "page_number", "chunk_index"),
        # A vector is useless without knowing which model made it.
        CheckConstraint(
            "(embedding IS NULL) = (embedding_model IS NULL)", name="embedding_has_model"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int]
    page_number: Mapped[int]
    chunk_index: Mapped[int]
    text: Mapped[str]
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None]


# --- Facts ---


class Metric(Base):
    __tablename__ = "metrics"

    name: Mapped[str] = mapped_column(primary_key=True)  # e.g. net_profit
    label: Mapped[str]
    # True for balance sheet items (a balance on period_end), False for income and cash flow.
    is_point_in_time: Mapped[bool]


class MetricAlias(Base):
    __tablename__ = "metric_aliases"
    # The same line item can mean different things for a bank and a non-bank.
    __table_args__ = (
        Index(
            "uq_metric_aliases_lower_alias_is_bank", text("lower(alias)"), "is_bank", unique=True
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    metric: Mapped[str] = mapped_column(ForeignKey("metrics.name"))
    alias: Mapped[str]
    is_bank: Mapped[bool]


class FinancialFact(Base):
    __tablename__ = "financial_facts"
    __table_args__ = (
        # Together these stop a fact from citing a missing page or another company's filing.
        ForeignKeyConstraint(
            ["document_id", "page_number"], ["pages.document_id", "pages.page_number"]
        ),
        ForeignKeyConstraint(
            ["document_id", "company_id"],
            ["documents.id", "documents.company_id"],
            name="fk_financial_facts_document_company",
        ),
        CheckConstraint(FISCAL_YEAR_CHECK, name="fiscal_year"),
        CheckConstraint(PERIOD_CHECK, name="period"),
        # The dates come from the table header and the label from our parser, so a mismatch
        # means the wrong column was read.
        CheckConstraint(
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
            name="period_dates",
        ),
        CheckConstraint("basis IN ('consolidated', 'standalone')", name="basis"),
        CheckConstraint(
            "unit IN ('inr', 'inr_per_share', 'percent', 'ratio', 'count')", name="unit"
        ),
        # One scale on write: rupee amounts in crore, everything else unscaled.
        CheckConstraint("scale = CASE unit WHEN 'inr' THEN 'crore' ELSE 'one' END", name="scale"),
        CheckConstraint("value NOT IN ('NaN', 'Infinity', '-Infinity')", name="value_is_a_number"),
        CheckConstraint("(prompt_version IS NULL) = (model_name IS NULL)", name="prompt_has_model"),
        CheckConstraint("superseded_by <> id", name="not_superseded_by_itself"),
        Index(
            "uq_financial_facts_live",
            "company_id",
            "metric",
            "fiscal_year",
            "period",
            "basis",
            unique=True,
            postgresql_where=text("superseded_by IS NULL"),
        ),
    )

    # A UUID made by the writer: a restatement needs the new ID before the new row exists.
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    company_id: Mapped[int]
    metric: Mapped[str] = mapped_column(ForeignKey("metrics.name"))
    fiscal_year: Mapped[int]  # the year it ends in: FY25 = 2025
    period: Mapped[str]
    period_start: Mapped[date]
    period_end: Mapped[date]
    basis: Mapped[str]

    value: Mapped[Decimal]
    unit: Mapped[str]
    scale: Mapped[str]
    original_value: Mapped[Decimal]
    original_unit: Mapped[str]  # as printed, e.g. "₹ in lakhs"

    document_id: Mapped[int]
    page_number: Mapped[int]
    # Deferred: the old row is marked first, before the new row it points to is inserted.
    superseded_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("financial_facts.id", deferrable=True, initially="DEFERRED")
    )

    parser_version: Mapped[str]
    extraction_run_id: Mapped[UUID]
    prompt_version: Mapped[str | None]  # both null when rules, not an LLM, read the table
    model_name: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ReviewItem(Base):
    """A candidate fact that failed validation. It is never used in an answer."""

    __tablename__ = "review_queue"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "page_number"], ["pages.document_id", "pages.page_number"]
        ),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="status"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    document_id: Mapped[int]
    page_number: Mapped[int]
    candidate: Mapped[dict[str, Any]]
    reason: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="pending")
    extraction_run_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# --- Ingestion queue ---


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'dead')", name="status"),
        CheckConstraint("attempts >= 0", name="attempts"),
        Index(
            "uq_jobs_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    # Retry time while queued, lease end while running. A killed worker's job becomes due again.
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    last_error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# --- Questions and answers ---


class Query(Base):
    __tablename__ = "queries"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    question: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (
        # Last line of defence behind the citation verifier.
        CheckConstraint(
            "refused OR (jsonb_array_length(claims) > 0 AND jsonb_array_length(citations) > 0)",
            name="cited_or_refused",
        ),
    )

    # Random, because GET /answers/{id} is public and a counter could be guessed.
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    query_id: Mapped[UUID] = mapped_column(ForeignKey("queries.id"))
    refused: Mapped[bool]
    claims: Mapped[list[dict[str, Any]]]
    citations: Mapped[list[dict[str, Any]]]
    trace_id: Mapped[str]

    # The versions in force when it was answered. Each cited fact and chunk has its own stamps.
    parser_version: Mapped[str]
    extraction_run_id: Mapped[UUID]
    prompt_version: Mapped[str]
    model_name: Mapped[str]
    embedding_model: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# --- Evals ---


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    git_commit: Mapped[str]
    subset: Mapped[str]
    config: Mapped[dict[str, Any]]  # models, prompt versions, retrieval settings
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]  # null while running or interrupted, so it can resume


class EvalResult(Base):
    __tablename__ = "eval_results"
    __table_args__ = (
        CheckConstraint(
            "failure_tag IN ('retrieval_miss', 'extraction_error', 'wrong_route', "
            "'unit_error', 'unsupported_claim', 'false_refusal')",
            name="failure_tag",
        ),
    )

    # The key makes a resumed run skip or overwrite a question, never count it twice.
    eval_run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id"), primary_key=True)
    question_id: Mapped[str] = mapped_column(primary_key=True)
    answer_id: Mapped[UUID | None] = mapped_column(ForeignKey("answers.id"))
    scores: Mapped[dict[str, Any]]
    failure_tag: Mapped[str | None]
