import csv
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from ingest.manifest import Row, check, load, sha256

SEED = Path(__file__).parents[2] / "db" / "seed"
PILOT = {"RELIANCE", "TCS", "INFY", "HDFCBANK"}
# The mix in ADR 0004: the same eight documents for every company.
SLOTS = {
    ("annual_report", 2024, "FY"),
    ("annual_report", 2025, "FY"),
    ("annual_report", 2026, "FY"),
    ("quarterly_results", 2026, "Q2"),
    ("quarterly_results", 2026, "Q4"),
    ("concall_transcript", 2025, "Q4"),
    ("concall_transcript", 2026, "Q4"),
    ("investor_presentation", 2026, "Q4"),
}


def seed(name: str) -> list[dict[str, str]]:
    with (SEED / name).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def row(**changes: object) -> Row:
    values = {
        "ticker": "TCS",
        "doc_type": "annual_report",
        "fiscal_year": 2026,
        "period": "FY",
        "status": "pending",
        "source_url": "https://example.com/ar.pdf",
        "sha256": "",
        "notes": "",
    }
    return Row(**values | changes)


# --- The committed manifest and seed data ---


def test_manifest_has_eight_documents_for_each_seeded_company() -> None:
    rows = load()
    companies = [company["ticker"] for company in seed("companies.csv")]

    assert len(rows) == 160
    assert {r.ticker for r in rows} == set(companies)
    for ticker in companies:
        slots = {(r.doc_type, r.fiscal_year, r.period) for r in rows if r.ticker == ticker}
        assert slots == SLOTS, ticker


def test_every_missing_url_says_where_to_look() -> None:
    for r in load():
        if r.source_url == "missing":
            assert r.notes, r.filename


def test_pilot_companies_were_searched() -> None:
    pilot = [r for r in load() if r.ticker in PILOT]
    assert len(pilot) == 32
    assert all("Not searched yet" not in r.notes for r in pilot)


def test_seed_companies_and_aliases() -> None:
    companies = seed("companies.csv")
    aliases = seed("company_aliases.csv")
    tickers = {company["ticker"] for company in companies}

    assert len(companies) == 20
    assert {c["ticker"] for c in companies if c["is_bank"] == "true"} == {"HDFCBANK", "ICICIBANK"}
    assert {c["is_bank"] for c in companies} == {"true", "false"}
    assert {alias["ticker"] for alias in aliases} == tickers  # every company has one
    lowered = Counter(alias["alias"].lower() for alias in aliases)
    assert [alias for alias, n in lowered.items() if n > 1] == []


# --- Row rules ---


def test_filename_is_safe_for_any_ticker() -> None:
    assert row(ticker="M&M").filename == "M-M_FY2026_annual_report.pdf"
    assert row(doc_type="concall_transcript", period="Q4").filename == (
        "TCS_FY2026_Q4_concall_transcript.pdf"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"sha256": "a" * 64},  # pending with a hash
        {"status": "downloaded"},  # downloaded without a hash
        {"status": "downloaded", "sha256": "a" * 64, "source_url": "missing"},
        {"source_url": "http://example.com/ar.pdf"},
        {"source_url": ""},
        {"fiscal_year": 2023},
        {"doc_type": "press_release"},
    ],
)
def test_bad_row_is_rejected(changes: dict) -> None:
    with pytest.raises(ValidationError):
        row(**changes)


# --- Checking data/raw/ ---


def pdf(folder: Path, name: str, body: bytes = b"%PDF-1.7 test") -> Path:
    path = folder / name
    path.write_bytes(body)
    return path


def test_new_download_gets_its_hash(tmp_path: Path) -> None:
    rows = [row()]
    path = pdf(tmp_path, rows[0].filename)

    assert check(rows, tmp_path) == ([], [])
    assert (rows[0].status, rows[0].sha256) == ("downloaded", sha256(path))


def test_recorded_file_that_still_matches_is_fine(tmp_path: Path) -> None:
    path = pdf(tmp_path, row().filename)
    rows = [row(status="downloaded", sha256=sha256(path))]

    assert check(rows, tmp_path) == ([], [])


@pytest.mark.parametrize(
    ("make_file", "rows", "message"),
    [
        (lambda d: pdf(d, "tcs-annual-report.pdf"), [row()], "not in the manifest"),
        (lambda d: pdf(d, row().filename, b"<html>403"), [row()], "not a PDF"),
        (lambda d: pdf(d, row().filename), [row(source_url="missing")], "add the URL"),
        (
            lambda d: pdf(d, row().filename),
            [row(status="downloaded", sha256="b" * 64)],
            "file changed",
        ),
    ],
    ids=["unknown name", "html page", "no url", "changed"],
)
def test_bad_file_is_reported(tmp_path: Path, make_file, rows: list[Row], message: str) -> None:
    make_file(tmp_path)

    errors, _ = check(rows, tmp_path)

    assert len(errors) == 1 and message in errors[0]
    assert rows[0].sha256 in ("", "b" * 64)  # nothing recorded for a bad file


def test_same_file_under_two_names_is_reported(tmp_path: Path) -> None:
    rows = [row(), row(fiscal_year=2025)]
    for r in rows:
        pdf(tmp_path, r.filename)

    errors, _ = check(rows, tmp_path)

    assert any("under two names" in error for error in errors)


def test_downloaded_file_absent_here_is_only_a_warning(tmp_path: Path) -> None:
    rows = [row(status="downloaded", sha256="c" * 64)]

    errors, warnings = check(rows, tmp_path)

    assert errors == []
    assert "not in" in warnings[0]


def test_update_records_new_files_and_errors_block_it(tmp_path: Path, monkeypatch) -> None:
    import ingest.manifest as manifest

    raw, path = tmp_path / "raw", tmp_path / "manifest.csv"
    raw.mkdir()
    manifest.save([row(), row(fiscal_year=2025)], path)
    monkeypatch.setattr(manifest, "MANIFEST", path)
    monkeypatch.setattr(manifest, "RAW", raw)
    monkeypatch.setattr(manifest, "ROOT", tmp_path)

    pdf(raw, row().filename)
    pdf(raw, row(fiscal_year=2025).filename, b"<html>403")
    assert manifest.main(update=True) == 1
    assert {r.status for r in manifest.load(path)} == {"pending"}  # nothing written

    (raw / row(fiscal_year=2025).filename).unlink()
    assert manifest.main(update=True) == 0
    assert [r.status for r in manifest.load(path)] == ["downloaded", "pending"]
    assert manifest.main(update=False) == 0  # running again changes nothing
