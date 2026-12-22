"""Load companies and their aliases from db/seed/*.csv. Safe to run again: it updates in place.

Usage: uv run python -m app.db.seed
"""

import csv
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Company, CompanyAlias
from app.db.session import get_engine

SEED_DIR = Path(__file__).parents[2] / "db" / "seed"


def read_csv(name: str) -> list[dict[str, str]]:
    with (SEED_DIR / name).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def load_companies(session: Session) -> None:
    companies = [
        {"ticker": row["ticker"], "name": row["name"], "is_bank": row["is_bank"] == "true"}
        for row in read_csv("companies.csv")
    ]
    # Upsert, not delete: documents will point to these rows.
    statement = insert(Company).values(companies)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[Company.ticker],
            set_={"name": statement.excluded.name, "is_bank": statement.excluded.is_bank},
        )
    )
    ids = dict(session.execute(select(Company.ticker, Company.id)).all())
    # Nothing references aliases, so replacing them also removes ones deleted from the file.
    session.execute(delete(CompanyAlias).where(CompanyAlias.company_id.in_(ids.values())))
    session.add_all(
        CompanyAlias(company_id=ids[row["ticker"]], alias=row["alias"])
        for row in read_csv("company_aliases.csv")
    )
    session.flush()


if __name__ == "__main__":
    with Session(get_engine()) as session, session.begin():
        load_companies(session)
    print("Loaded companies and aliases.")
