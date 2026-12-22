from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Company, CompanyAlias
from app.db.seed import load_companies, read_csv


def test_seed_loads_and_can_run_again(session: Session) -> None:
    load_companies(session)
    load_companies(session)

    assert session.scalar(select(func.count()).select_from(Company)) == 20
    assert session.scalar(select(func.count()).select_from(CompanyAlias)) == len(
        read_csv("company_aliases.csv")
    )
    banks = session.scalars(select(Company.ticker).where(Company.is_bank)).all()
    assert sorted(banks) == ["HDFCBANK", "ICICIBANK"]


def test_alias_finds_renamed_company(session: Session) -> None:
    load_companies(session)

    found = session.scalar(
        select(Company.ticker)
        .join(CompanyAlias, CompanyAlias.company_id == Company.id)
        .where(func.lower(CompanyAlias.alias) == "zomato")
    )

    assert found == "ETERNAL"
