"""The queue, worker and object store together, on real Postgres and MinIO."""

import multiprocessing
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, func, select, update
from sqlalchemy.orm import Session

import ingest.enqueue
import ingest.worker
from app.core.config import get_settings
from app.db.models import Chunk, Company, Document, Job, Page
from ingest.enqueue import enqueue
from ingest.manifest import Row, sha256
from ingest.parsers.pdf import ParsedPage, parse_pdf
from ingest.store import Store, key
from ingest.worker import Worker
from tests.integration.conftest import alembic_config, temporary_database

SHORT = timedelta(seconds=1)


class FakeModel:
    def token_starts(self, text: str) -> list[int]:
        return [i for i in range(len(text)) if i == 0 or text[i - 1].isspace()]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * 383 for _ in texts]


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A database of its own: these tests commit, so they cannot share one."""
    with temporary_database() as engine:
        command.upgrade(alembic_config(engine), "head")
        with Session(engine) as session, session.begin():
            session.add(Company(ticker="TCS", name="Tata Consultancy Services", is_bank=False))
        yield engine


@pytest.fixture
def store() -> Iterator[Store]:
    store = Store(get_settings().model_copy(update={"s3_bucket": f"test-{uuid4().hex}"}))
    store.create_bucket()
    yield store
    for item in store.client.list_objects_v2(Bucket=store.bucket).get("Contents", []):
        store.client.delete_object(Bucket=store.bucket, Key=item["Key"])
    store.client.delete_bucket(Bucket=store.bucket)


def filing(folder: Path, year: int = 2025, content: bytes | None = None) -> tuple[Row, Path]:
    path = folder / f"TCS_FY{year}_annual_report.pdf"
    if content is None:
        document = pymupdf.open()
        for number in (1, 2):
            page = document.new_page()
            page.insert_text((72, 72), f"FY{year} page {number}: net profit was 48,797 crore")
        content = document.tobytes()
    path.write_bytes(content)
    row = Row(
        ticker="TCS",
        doc_type="annual_report",
        fiscal_year=year,
        period="FY",
        status="downloaded",
        source_url="https://example.com/ar.pdf",
        sha256=sha256(path),
        notes="",
    )
    return row, path


def jobs(engine: Engine) -> list[tuple[str, int]]:
    with Session(engine) as session:
        return [
            tuple(row) for row in session.execute(select(Job.status, Job.attempts).order_by(Job.id))
        ]


def count(engine: Engine, table: type) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(table))


def make_due(engine: Engine) -> None:
    """Skip the wait for a retry or for a lease to run out."""
    with Session(engine) as session, session.begin():
        session.execute(update(Job).values(run_after=func.now() - timedelta(seconds=1)))


def everything(engine: Engine) -> list[list[tuple]]:
    with Session(engine) as session:
        return [
            [tuple(row) for row in session.execute(select(*table.__table__.columns)).all()]
            for table in (Document, Page, Chunk, Job)
        ]


def test_ingest_then_ingest_again_changes_nothing(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    row, path = filing(tmp_path)
    worker = Worker(engine, store, FakeModel())

    assert enqueue(engine, store, row, path)
    assert not enqueue(engine, store, row, path)  # already queued
    assert worker.run() == 1
    assert jobs(engine) == [("done", 1)]
    assert (count(engine, Page), count(engine, Chunk)) == (2, 2)

    before = str(everything(engine))
    assert not enqueue(engine, store, row, path)  # already ingested
    assert worker.run() == 0
    assert str(everything(engine)) == before


def test_new_parser_version_updates_pages_in_place(
    engine: Engine, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row, path = filing(tmp_path)
    enqueue(engine, store, row, path)
    Worker(engine, store, FakeModel()).run()

    for module in (ingest.enqueue, ingest.worker):
        monkeypatch.setattr(module, "PARSER_VERSION", "next")
    assert enqueue(engine, store, row, path)
    Worker(engine, store, FakeModel()).run()

    assert (count(engine, Document), count(engine, Page), count(engine, Chunk)) == (1, 2, 2)
    with Session(engine) as session:
        assert set(session.scalars(select(Page.parser_version))) == {"next"}


def hang(url: str, bucket: str, reached: object) -> None:
    """Runs in its own process: claims the job, then never finishes."""

    def parse(data: bytes) -> list[ParsedPage]:
        reached.set()
        time.sleep(600)
        return []

    store = Store(get_settings().model_copy(update={"s3_bucket": bucket}))
    Worker(create_engine(url), store, FakeModel(), parse, lease=SHORT).run()


def test_killed_workers_job_is_retried(engine: Engine, store: Store, tmp_path: Path) -> None:
    enqueue(engine, store, *filing(tmp_path))
    context = multiprocessing.get_context("spawn")
    reached = context.Event()
    url = engine.url.render_as_string(hide_password=False)
    process = context.Process(target=hang, args=(url, store.bucket, reached))
    process.start()
    try:
        assert reached.wait(30)
        second = Worker(engine, store, FakeModel())
        assert second.run() == 0  # the first worker is alive and holds the lease
    finally:
        process.kill()  # SIGKILL: no cleanup code runs
        process.join()
    assert process.exitcode == -9
    assert jobs(engine) == [("running", 1)]

    time.sleep(SHORT.total_seconds() + 0.2)

    assert second.run() == 1
    assert jobs(engine) == [("done", 2)]
    assert (count(engine, Page), count(engine, Chunk)) == (2, 2)


def test_job_longer_than_its_lease_completes_exactly_once(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    enqueue(engine, store, *filing(tmp_path))
    parsed = []

    def slow(data: bytes) -> list[ParsedPage]:
        parsed.append(1)
        time.sleep(3 * SHORT.total_seconds())
        return parse_pdf(data)

    first = Worker(engine, store, FakeModel(), slow, lease=SHORT)
    second = Worker(engine, store, FakeModel(), slow, lease=SHORT)
    thread = threading.Thread(target=first.run)
    thread.start()
    while not parsed:
        time.sleep(0.01)
    while thread.is_alive():
        assert second.run() == 0
        time.sleep(0.05)
    thread.join()

    assert len(parsed) == 1
    assert jobs(engine) == [("done", 1)]
    assert (count(engine, Page), count(engine, Chunk)) == (2, 2)


def test_lease_that_expires_on_the_last_attempt_ends_as_dead(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    row, path = filing(tmp_path)
    enqueue(engine, store, row, path)
    worker = Worker(engine, store, FakeModel())
    for attempt in (1, 2, 3):  # each worker takes the job and is never heard of again
        claim = worker.claim()
        assert claim.attempt == attempt
        make_due(engine)

    assert worker.claim() is None
    assert jobs(engine) == [("dead", 3)]
    worker.work(claim)  # the third worker was only slow, and comes back
    assert jobs(engine) == [("dead", 3)]
    assert count(engine, Page) == 0

    assert enqueue(engine, store, row, path)  # queueing again is how to retry a dead job
    assert worker.run() == 1
    assert jobs(engine) == [("dead", 3), ("done", 1)]


def test_worker_that_lost_its_lease_cannot_write(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    enqueue(engine, store, *filing(tmp_path))
    stalled = Worker(
        engine, store, FakeModel(), parse=lambda data: [ParsedPage(1, "written by the old worker")]
    )
    claim = stalled.claim()
    make_due(engine)
    assert Worker(engine, store, FakeModel()).run() == 1
    before = str(everything(engine))

    stalled.work(claim)

    assert str(everything(engine)) == before


def test_broken_pdf_ends_as_dead_after_three_attempts(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    enqueue(engine, store, *filing(tmp_path, content=b"%PDF-1.7 not really"))
    worker = Worker(engine, store, FakeModel())

    seen = []
    for _ in range(3):
        assert worker.run() == 1  # the retry is not due yet, so run() stops
        seen += jobs(engine)
        make_due(engine)

    assert seen == [("queued", 1), ("queued", 2), ("dead", 3)]
    assert worker.run() == 0
    with Session(engine) as session:
        assert session.scalar(select(Job.last_error))


def test_locked_job_is_skipped_and_no_job_is_claimed_twice(
    engine: Engine, store: Store, tmp_path: Path
) -> None:
    for year in (2024, 2025, 2026):
        enqueue(engine, store, *filing(tmp_path, year))
    worker = Worker(engine, store, FakeModel())

    with Session(engine) as other, other.begin():
        locked = other.scalar(select(Job.id).order_by(Job.id).limit(1).with_for_update())
        claimed = [worker.claim(), worker.claim()]  # would hang here without SKIP LOCKED
        assert worker.claim() is None
    claimed.append(worker.claim())

    assert claimed[2].job_id == locked
    assert len({claim.job_id for claim in claimed}) == 3


def test_changed_file_is_refused(engine: Engine, store: Store, tmp_path: Path) -> None:
    row, path = filing(tmp_path)
    path.write_bytes(path.read_bytes() + b" ")

    with pytest.raises(ValueError, match="does not match the manifest"):
        enqueue(engine, store, row, path)
    assert count(engine, Document) == 0


def test_damaged_object_is_refused(store: Store) -> None:
    store.client.put_object(Bucket=store.bucket, Key=key("a" * 64), Body=b"other bytes")

    with pytest.raises(ValueError, match="does not match its hash"):
        store.get("a" * 64)
