"""Take filings from the queue and store their pages, chunks and vectors.

Usage: uv run python -m ingest.worker    (stops when nothing is due; several can run at once)

A worker holds a job through a lease (jobs.run_after) and renews it while it works. If the
worker dies, the lease runs out and another worker takes the job. `attempts` goes up with every
claim, so it also tells an old worker that the job is no longer its own.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models import Chunk, Document, Job, Page
from app.db.session import get_engine
from app.services.embedding import EMBEDDING_MODEL, Embedder
from ingest.parsers.chunks import split
from ingest.parsers.pdf import PARSER_VERSION, ParsedPage, parse_pdf
from ingest.store import Store

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_AFTER = [timedelta(minutes=1), timedelta(minutes=5)]  # after the 1st and 2nd failure
LEASE = timedelta(minutes=15)
# A worker that is stuck must lose its job in the end, however well its renewals work.
MAX_RENEWALS = 24  # with a 15-minute lease renewed every 5 minutes: 2 hours


class LeaseLostError(Exception):
    """Another worker owns the job now, so this one must not write anything."""


class TextModel(Protocol):
    def token_starts(self, text: str) -> list[int]: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Claim:
    job_id: int
    document_id: int
    content_hash: str
    attempt: int


@dataclass
class Worker:
    engine: Engine
    store: Store
    model: TextModel
    parse: Callable[[bytes], list[ParsedPage]] = parse_pdf
    lease: timedelta = LEASE

    def run(self) -> int:
        """Work until nothing is due. Returns the number of jobs tried."""
        tried = 0
        while claim := self.claim():
            tried += 1
            self.work(claim)
        return tried

    def claim(self) -> Claim | None:
        """Take one due job. All times come from the database clock."""
        due = Job.run_after <= func.now()
        with Session(self.engine) as session, session.begin():
            # A job that kills its worker every time never reaches fail(), so it is buried here.
            session.execute(
                update(Job)
                .where(Job.status == "running", due, Job.attempts >= MAX_ATTEMPTS)
                .values(status="dead", last_error="worker died or stalled on the last attempt")
            )
            job = session.scalar(
                select(Job)
                .where(Job.status.in_(["queued", "running"]), due, Job.attempts < MAX_ATTEMPTS)
                .order_by(Job.run_after, Job.id)
                .limit(1)
                .with_for_update(skip_locked=True)  # other workers move on to the next job
            )
            if job is None:
                return None
            job.status = "running"
            job.attempts += 1
            job.run_after = func.now() + self.lease
            document = session.get_one(Document, job.document_id)
            return Claim(job.id, document.id, document.content_hash, job.attempts)

    def work(self, claim: Claim) -> None:
        extra = {"job_id": claim.job_id, "document_id": claim.document_id, "attempt": claim.attempt}
        logger.info("job started", extra=extra)
        try:
            # Nothing slow happens inside a database transaction.
            with self.renewed_lease(claim):
                pages = self.parse(self.store.get(claim.content_hash))
                chunks = [
                    (page.number, index, text)
                    for page in pages
                    for index, text in enumerate(
                        split(page.text, self.model.token_starts(page.text))
                    )
                ]
                vectors = self.model.embed([text for *_, text in chunks])
                self.save(claim, pages, chunks, vectors)
        except LeaseLostError:
            logger.warning("job taken over by another worker, result dropped", extra=extra)
        except Exception as error:
            logger.exception("job failed", extra=extra)
            self.fail(claim, error)
        else:
            logger.info("job done", extra=extra | {"pages": len(pages), "chunks": len(chunks)})

    @contextmanager
    def renewed_lease(self, claim: Claim) -> Iterator[None]:
        stop = threading.Event()

        def renew() -> None:
            for _ in range(MAX_RENEWALS):
                if stop.wait(self.lease.total_seconds() / 3):
                    return
                try:
                    with Session(self.engine) as session, session.begin():
                        session.execute(
                            update(Job)
                            .where(*mine(claim))
                            .values(run_after=func.now() + self.lease)
                        )
                except Exception:  # try again at the next turn; the lease outlasts two misses
                    logger.exception("lease not renewed", extra={"job_id": claim.job_id})

        thread = threading.Thread(target=renew, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def save(
        self,
        claim: Claim,
        pages: list[ParsedPage],
        chunks: list[tuple[int, int, str]],
        vectors: list[list[float]],
    ) -> None:
        """Everything in one transaction, so a crash leaves either all of it or nothing."""
        with Session(self.engine) as session, session.begin():
            job = session.scalar(select(Job).where(*mine(claim)).with_for_update())
            if job is None:
                raise LeaseLostError
            document_id = claim.document_id
            # Upsert, because facts will point to these pages when a filing is ingested again.
            statement = insert(Page)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[Page.document_id, Page.page_number],
                    set_={
                        column.name: statement.excluded[column.name]
                        for column in Page.__table__.columns
                        if not column.primary_key
                    },
                ),
                [
                    {
                        "document_id": document_id,
                        "page_number": page.number,
                        "text": page.text,
                        "text_method": page.text_method,
                        "issues": page.issues,
                        "unreadable_numbers": page.unreadable_numbers,
                        "ocr_engine": page.ocr_engine,
                        "parser_version": PARSER_VERSION,
                    }
                    for page in pages
                ],
            )
            session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            session.add_all(
                Chunk(
                    document_id=document_id,
                    page_number=number,
                    chunk_index=index,
                    text=text,
                    embedding=vector,
                    embedding_model=EMBEDDING_MODEL,
                )
                for (number, index, text), vector in zip(chunks, vectors, strict=True)
            )
            job.status = "done"
            job.last_error = None

    def fail(self, claim: Claim, error: Exception) -> None:
        values = {"last_error": f"{type(error).__name__}: {error}"[:1000]}
        if claim.attempt >= MAX_ATTEMPTS:
            values["status"] = "dead"
        else:
            values |= {
                "status": "queued",
                "run_after": func.now() + RETRY_AFTER[claim.attempt - 1],
            }
        with Session(self.engine) as session, session.begin():
            session.execute(update(Job).where(*mine(claim)).values(**values))


def mine(claim: Claim) -> tuple:
    """True only while no other worker has claimed the job since."""
    return Job.id == claim.job_id, Job.attempts == claim.attempt, Job.status == "running"


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = get_engine()
    Worker(engine, Store(settings), Embedder()).run()
    with Session(engine) as session:
        counts = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    print("nothing due;", ", ".join(f"{n} {status}" for status, n in sorted(counts)) or "no jobs")


if __name__ == "__main__":
    main()
