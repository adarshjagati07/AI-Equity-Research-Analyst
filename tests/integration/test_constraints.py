"""The database itself must refuse bad rows, whatever the code above it does."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Answer,
    Base,
    Chunk,
    Company,
    CompanyAlias,
    Document,
    FinancialFact,
    Job,
    Metric,
    MetricAlias,
    Page,
    Query,
)

HASH = "a" * 64


@pytest.fixture
def filing(session: Session) -> Document:
    """One company with one filing that has a page 1."""
    company = Company(ticker="TCS", name="Tata Consultancy Services", is_bank=False)
    metric = Metric(name="net_profit", label="Net profit", is_point_in_time=False)
    session.add_all([company, metric])
    session.flush()
    filing = document(company)
    session.add(filing)
    session.flush()
    session.add(page(filing))
    session.flush()
    return filing


def document(company: Company, **changes: object) -> Document:
    values = {
        "company_id": company.id,
        "doc_type": "annual_report",
        "fiscal_year": 2025,
        "period": "FY",
        "source_url": "https://example.com/ar.pdf",
        "content_hash": HASH,
    }
    return Document(**values | changes)


def page(filing: Document, **changes: object) -> Page:
    values = {
        "document_id": filing.id,
        "page_number": 1,
        "text": "Net profit 48,797",
        "text_method": "embedded",
        "issues": [],
        "unreadable_numbers": 0,
        "parser_version": "1",
    }
    return Page(**values | changes)


def fact(filing: Document, **changes: object) -> FinancialFact:
    values = {
        "id": uuid4(),
        "company_id": filing.company_id,
        "metric": "net_profit",
        "fiscal_year": 2025,
        "period": "FY",
        "period_start": date(2024, 4, 1),
        "period_end": date(2025, 3, 31),
        "basis": "consolidated",
        "value": Decimal("48797"),
        "unit": "inr",
        "scale": "crore",
        "original_value": Decimal("4879700"),
        "original_unit": "₹ in lakhs",
        "document_id": filing.id,
        "page_number": 1,
        "parser_version": "1",
        "extraction_run_id": uuid4(),
    }
    return FinancialFact(**values | changes)


def chunk(filing: Document, **changes: object) -> Chunk:
    values = {"document_id": filing.id, "page_number": 1, "chunk_index": 0, "text": "Net profit"}
    return Chunk(**values | changes)


def answer(query: Query, **changes: object) -> Answer:
    values = {
        "query_id": query.id,
        "refused": False,
        "claims": [{"text": "Net profit was ₹48,797 crore"}],
        "citations": [{"document_id": 1, "page_number": 1}],
        "trace_id": "trace",
        "parser_version": "1",
        "extraction_run_id": uuid4(),
        "prompt_version": "1",
        "model_name": "model",
        "embedding_model": "bge-small",
    }
    return Answer(**values | changes)


def assert_rejected(session: Session, row: Base, constraint: str) -> None:
    """Naming the constraint proves the row failed for the reason under test."""
    session.add(row)
    with pytest.raises(IntegrityError) as error:
        session.flush()
    assert error.value.orig.diag.constraint_name == constraint


# --- Filings ---


def test_same_file_cannot_be_stored_twice(session: Session, filing: Document) -> None:
    company = session.get_one(Company, filing.company_id)
    assert_rejected(session, document(company), "uq_documents_content_hash")


def test_two_digit_fiscal_year_is_rejected(session: Session, filing: Document) -> None:
    company = session.get_one(Company, filing.company_id)
    row = document(company, content_hash="b" * 64, fiscal_year=25)
    assert_rejected(session, row, "ck_documents_fiscal_year")


def test_aliases_ignore_case(session: Session, filing: Document) -> None:
    session.add(CompanyAlias(company_id=filing.company_id, alias="Tata Consultancy"))
    session.flush()
    row = CompanyAlias(company_id=filing.company_id, alias="TATA consultancy")
    assert_rejected(session, row, "uq_company_aliases_lower_alias")


def test_bank_and_non_bank_can_map_one_alias_differently(
    session: Session, filing: Document
) -> None:
    session.add_all(
        [MetricAlias(metric="net_profit", alias="PAT", is_bank=bank) for bank in (True, False)]
    )
    session.flush()
    row = MetricAlias(metric="net_profit", alias="pat", is_bank=True)
    assert_rejected(session, row, "uq_metric_aliases_lower_alias_is_bank")


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"text_method": "guessed"}, "ck_pages_text_method"),
        ({"issues": ["ocr_layer", "typo"]}, "ck_pages_issues"),
        ({"text_method": "ocr"}, "ck_pages_ocr_has_engine"),
        ({"text_method": "repaired"}, "ck_pages_ocr_has_engine"),
        ({"ocr_engine": "rapidocr 3"}, "ck_pages_ocr_has_engine"),
        ({"unreadable_numbers": -1}, "ck_pages_unreadable_numbers"),
    ],
)
def test_page_must_say_how_it_was_read(
    session: Session, filing: Document, changes: dict, constraint: str
) -> None:
    assert_rejected(session, page(filing, page_number=2, **changes), constraint)


# --- Chunks and vectors ---


@pytest.mark.parametrize(
    "half", [{"embedding": [0.1] * 384}, {"embedding_model": "bge-small"}], ids=["vector", "model"]
)
def test_embedding_and_model_go_together(session: Session, filing: Document, half: dict) -> None:
    assert_rejected(session, chunk(filing, **half), "ck_chunks_embedding_has_model")


def test_chunk_can_wait_for_its_embedding(session: Session, filing: Document) -> None:
    session.add(chunk(filing))
    session.flush()


def test_chunk_needs_a_real_page(session: Session, filing: Document) -> None:
    assert_rejected(session, chunk(filing, page_number=99), "fk_chunks_document_id_pages")


def test_wrong_vector_size_is_rejected(session: Session, filing: Document) -> None:
    session.add(chunk(filing, embedding=[0.1] * 768, embedding_model="bge-base"))
    with pytest.raises(DBAPIError, match="expected 384 dimensions"):
        session.flush()


def test_nearest_vector_is_found(session: Session, filing: Document) -> None:
    for index in range(3):
        vector = [0.0] * 384
        vector[index] = 1.0
        session.add(chunk(filing, chunk_index=index, embedding=vector, embedding_model="bge-small"))
    session.flush()
    question = [0.1, 0.9] + [0.0] * 382

    order = select(Chunk.chunk_index).order_by(Chunk.embedding.cosine_distance(question))

    assert session.scalars(order).all() == [1, 0, 2]


# --- Facts ---


def test_metric_must_say_if_it_is_point_in_time(session: Session) -> None:
    session.add(Metric(name="total_assets", label="Total assets", is_point_in_time=True))
    session.flush()

    session.add(Metric(name="total_equity", label="Total equity"))
    with pytest.raises(IntegrityError) as error:
        session.flush()
    assert error.value.orig.diag.column_name == "is_point_in_time"


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"page_number": 99}, "fk_financial_facts_document_id_pages"),
        ({"metric": "net_proft"}, "fk_financial_facts_metric_metrics"),
        ({"period": "Q5"}, "ck_financial_facts_period"),
        ({"basis": "both"}, "ck_financial_facts_basis"),
        ({"scale": "one"}, "ck_financial_facts_scale"),
        ({"unit": "usd", "scale": "one"}, "ck_financial_facts_unit"),
        ({"value": Decimal("NaN")}, "ck_financial_facts_value_is_a_number"),
        ({"prompt_version": "1"}, "ck_financial_facts_prompt_has_model"),
        ({"period": "Q4"}, "ck_financial_facts_period_dates"),
        ({"fiscal_year": 2024}, "ck_financial_facts_period_dates"),
        ({"period_end": date(2025, 3, 30)}, "ck_financial_facts_period_dates"),
    ],
)
def test_bad_fact_is_rejected(
    session: Session, filing: Document, changes: dict, constraint: str
) -> None:
    assert_rejected(session, fact(filing, **changes), constraint)


def test_fact_cannot_cite_another_companys_filing(session: Session, filing: Document) -> None:
    other = Company(ticker="INFY", name="Infosys", is_bank=False)
    session.add(other)
    session.flush()
    row = fact(filing, company_id=other.id)
    assert_rejected(session, row, "fk_financial_facts_document_company")


@pytest.mark.parametrize(
    ("period", "start", "end"),
    [
        ("Q1", date(2024, 4, 1), date(2024, 6, 30)),
        ("Q2", date(2024, 7, 1), date(2024, 9, 30)),
        ("Q3", date(2024, 10, 1), date(2024, 12, 31)),
        ("Q4", date(2025, 1, 1), date(2025, 3, 31)),
        ("H1", date(2024, 4, 1), date(2024, 9, 30)),
        ("9M", date(2024, 4, 1), date(2024, 12, 31)),
        ("FY", date(2024, 4, 1), date(2025, 3, 31)),
    ],
)
def test_fy25_period_dates(
    session: Session, filing: Document, period: str, start: date, end: date
) -> None:
    session.add(fact(filing, period=period, period_start=start, period_end=end))
    session.flush()


def test_decimal_value_is_exact(session: Session, filing: Document) -> None:
    row = fact(filing, value=Decimal("0.1") + Decimal("0.2"))
    session.add(row)
    session.flush()
    session.refresh(row)
    assert row.value == Decimal("0.3")


def test_only_one_live_value_per_fact(session: Session, filing: Document) -> None:
    session.add_all([fact(filing), fact(filing, basis="standalone")])
    session.flush()
    assert_rejected(session, fact(filing, value=Decimal("1")), "uq_financial_facts_live")


def test_restatement_replaces_the_live_value_and_keeps_the_old(
    session: Session, filing: Document
) -> None:
    old, new = fact(filing), fact(filing, value=Decimal("48553"))
    session.add(old)
    session.flush()

    session.execute(
        update(FinancialFact).where(FinancialFact.id == old.id).values(superseded_by=new.id)
    )
    session.add(new)
    session.flush()
    session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))  # what a commit would check

    live = select(FinancialFact.value).where(FinancialFact.superseded_by.is_(None))
    assert session.scalars(live).all() == [Decimal("48553")]
    assert len(session.scalars(select(FinancialFact)).all()) == 2


# --- Queue and answers ---


def test_one_active_job_per_document(session: Session, filing: Document) -> None:
    session.add(Job(document_id=filing.id, status="done"))
    session.add(Job(document_id=filing.id))
    session.flush()
    assert_rejected(session, Job(document_id=filing.id), "uq_jobs_active_document")


@pytest.mark.parametrize("missing", ["claims", "citations"])
def test_answer_without_evidence_must_be_a_refusal(session: Session, missing: str) -> None:
    query = Query(question="What was the net profit in FY25?")
    session.add(query)
    session.flush()
    session.add(answer(query, refused=True, claims=[], citations=[]))
    session.flush()
    assert_rejected(session, answer(query, **{missing: []}), "ck_answers_cited_or_refused")
