"""Upload the downloaded filings and queue them for the worker. Safe to run again.

Usage: uv run python -m ingest.enqueue
"""

import sys
from pathlib import Path

from sqlalchemy import Engine, exists, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Company, Document, Job, Page
from app.db.session import get_engine
from ingest.manifest import RAW, Row, load, sha256
from ingest.parsers.pdf import PARSER_VERSION
from ingest.store import Store


def enqueue(engine: Engine, store: Store, row: Row, path: Path) -> bool:
    """Returns False if the filing is already ingested or already queued."""
    if sha256(path) != row.sha256:
        raise ValueError(f"{path.name}: file does not match the manifest")
    store.put(path, row.sha256)  # before the job exists, so a worker always finds the file
    with Session(engine) as session, session.begin():
        company_id = session.scalar(select(Company.id).where(Company.ticker == row.ticker))
        if company_id is None:
            raise ValueError(f"{row.ticker} is not in the database; run python -m app.db.seed")
        session.execute(
            insert(Document)
            .values(
                company_id=company_id,
                doc_type=row.doc_type,
                fiscal_year=row.fiscal_year,
                period=row.period,
                source_url=row.source_url,
                content_hash=row.sha256,
            )
            .on_conflict_do_nothing(index_elements=[Document.content_hash])
        )
        document_id = session.scalar(select(Document.id).where(Document.content_hash == row.sha256))
        ingested = exists().where(
            Page.document_id == document_id, Page.parser_version == PARSER_VERSION
        )
        if session.scalar(select(ingested)):
            return False
        job = session.execute(
            insert(Job)
            .values(document_id=document_id)
            .on_conflict_do_nothing(
                index_elements=[Job.document_id],
                index_where=text("status IN ('queued', 'running')"),
            )
            .returning(Job.id)
        )
        return job.first() is not None


def main() -> int:
    store = Store(get_settings())
    store.create_bucket()
    queued = skipped = failed = 0
    for row in load():
        if row.status != "downloaded":
            continue
        try:
            if enqueue(get_engine(), store, row, RAW / row.filename):
                queued += 1
            else:
                skipped += 1
        except (OSError, ValueError) as error:
            failed += 1
            print("ERROR  ", error)
    print(f"{queued} queued, {skipped} already ingested or queued, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
