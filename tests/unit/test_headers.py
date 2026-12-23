"""Period, basis and unit from the headers of the same five real pages as test_tables.py."""

import json
from pathlib import Path

import pytest

from ingest.extractors.headers import Header, parse_period, read_header
from ingest.extractors.tables import Table, read_tables
from ingest.parsers.quality import Word

PAGES = Path(__file__).parent / "data" / "tables"


def headers(page: str) -> list[Header]:
    data = json.loads((PAGES / f"{page}.json").read_text())
    words = [Word(*word) for word in data["words"]]
    return [read_header(table, words, data["shape"]) for table in read_tables(words, data["shape"])]


def periods(header: Header) -> list[str]:
    return [f"{p.period} {p.fiscal_year}" if p else "none" for p in header.periods]


def header(*lines: str) -> Header:
    """A header above two columns of FY26 and FY25, with these lines of title."""
    words = [
        Word(text, 0.1 + 0.05 * i, 0.2 + 0.02 * y, 0.14 + 0.05 * i, 0.21 + 0.02 * y)
        for y, line in enumerate(lines)
        for i, text in enumerate(line.split())
    ]
    for text, x in (("2025-26", 0.75), ("2024-25", 0.95)):
        words.append(Word(text, x - 0.05, 0.3, x, 0.31))
    return read_header(Table(words, [(0.7, 0.75), (0.9, 0.95)], []), words, 1.4)


def test_infosys_half_year_is_not_the_full_year() -> None:
    cash_flow, segments = headers("infy_q2fy26_p15")

    assert periods(cash_flow) == ["H1 2026", "H1 2025"]
    assert periods(segments) == ["Q2 2026", "Q1 2026", "Q2 2025", "H1 2026", "H1 2025", "FY 2025"]
    for header in (cash_flow, segments):
        assert (header.basis, header.scale, header.problems) == ("consolidated", "crore", [])


def test_reliance_results() -> None:
    [header] = headers("reliance_q4fy26_p28")

    assert periods(header) == ["Q4 2026", "Q3 2026", "Q4 2025", "FY 2026", "FY 2025"]
    assert (header.basis, header.scale, header.problems) == ("standalone", "crore", [])


def test_hdfc_results() -> None:
    [header] = headers("hdfcbank_q2fy26_p1")

    assert periods(header) == ["Q2 2026", "Q1 2026", "Q2 2025", "H1 2026", "H1 2025", "FY 2025"]
    assert (header.basis, header.scale, header.problems) == ("standalone", "crore", [])


def test_reliance_cash_flow() -> None:
    [header] = headers("reliance_q2fy26_p25")

    assert periods(header) == ["H1 2026", "H1 2025"]
    assert (header.basis, header.scale, header.problems) == ("standalone", "crore", [])


def test_reliance_notes() -> None:
    liabilities, gearing, fair_value = headers("reliance_fy25_p126")

    assert periods(liabilities) == ["FY 2025", "FY 2024"]
    assert periods(gearing) == ["FY 2025", "FY 2024"]
    assert periods(fair_value) == ["FY 2025"] * 4 + ["FY 2024"] * 4
    # Columns with the same period can only be told apart by the rest of their heading.
    assert len(set(fair_value.headings)) == 8
    for header in (liabilities, gearing, fair_value):
        assert (header.basis, header.scale, header.problems) == ("consolidated", "crore", [])


def test_the_first_section_heading_is_not_part_of_the_header() -> None:
    [results] = headers("reliance_q4fy26_p28")
    *_, fair_value = headers("reliance_fy25_p126")

    assert results.sections == ["Income"]
    assert fair_value.sections == ["Financial Assets", "At Amortised Cost"]


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("Three months ended March 31, 2026", "Q4 2026"),
        ("Quarter ended December 31, 2025", "Q3 2026"),
        ("Nine months ended December 31, 2025", "9M 2026"),
        ("Six months ended 30th September, 2025", "H1 2026"),
        ("Year ended March 31, 2026", "FY 2026"),
        ("Year ended 31st Mar'26", "FY 2026"),
        ("As at 30.06.2025", "Q1 2026"),
        ("2024-25", "FY 2025"),
    ],
)
def test_period(heading: str, expected: str) -> None:
    period = parse_period(heading)
    assert period
    assert f"{period.period} {period.fiscal_year}" == expected


@pytest.mark.parametrize(
    "heading",
    [
        "",
        "March 31, 2026",  # a quarter or a year?
        "Year ended",
        "Year ended March 31,",  # 31 is the day, not the year
        "Quarter ended 30 Sep",
        "Quarter ended [unreadable]",
        "Year ended [unreadable] 2026",
        "Year ended March 30, 2026",  # not the last day, so something was misread
        "Year ended December 31, 2025",  # not an Indian fiscal year
        "Half year ended March 31, 2026",  # October to March has no label
        "Year ended March 31, 2026 March 31, 2025",
        "Year ended March 31, 2026 31.03.2025",
        "Quarter ended Year ended March 31, 2026",
        "2024-26",
        "2024-25 2023-24",
        "Quarter ended 2024-25",
    ],
)
def test_unclear_period_is_not_guessed(heading: str) -> None:
    assert parse_period(heading) is None


@pytest.mark.parametrize(
    ("unit", "scale"),
    [
        ("(₹ crore)", "crore"),
        ("(C in ‘000)", "thousand"),
        ("(₹ in lakhs, unless stated otherwise)", "lakh"),
        ("(In US$ million)", None),
        ("amounts of ₹ 447 crore (Previous Year ₹ 34 crore)", None),
        ("(₹ crore) (₹ lakh)", None),
    ],
)
def test_unit(unit: str, scale: str | None) -> None:
    result = header("Standalone Statement of Profit and Loss", unit)

    assert result.scale == scale
    assert periods(result) == ["FY 2026", "FY 2025"]
    assert result.problems == ([] if scale else ["no unit"])


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("Year ended [unreadable]tMar26", "FY 2026"),  # as read on Reliance's Q4 FY26 page 28
        ("Quarter ended [unreadable] June, 2025", "Q1 2026"),
        ("Half year ended September [unreadable], 2025", "H1 2026"),
        ("Nine months ended [unreadable] Dec 2025", "9M 2026"),
    ],
)
def test_unreadable_day_at_the_end_of_a_quarter(heading: str, expected: str) -> None:
    test_period(heading, expected)


@pytest.mark.parametrize("length", ["Quarter ended", "Year ended", "As at", "Nine months ended"])
@pytest.mark.parametrize("month", ["Jan", "Feb", "Apr", "May", "Jul", "Aug", "Oct", "Nov"])
def test_unreadable_day_in_any_other_month(length: str, month: str) -> None:
    assert parse_period(f"{length} [unreadable] {month} 2025") is None


def test_missing_or_double_basis_is_reported() -> None:
    assert header("Statement of Profit and Loss (₹ crore)").problems == ["no basis"]
    both = header("Standalone and Consolidated Results (₹ crore)")
    assert (both.basis, both.problems) == (None, ["no basis"])
