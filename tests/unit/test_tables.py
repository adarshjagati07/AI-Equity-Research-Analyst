"""Tables from word positions. On these five real pages, the order of the text misled a reader."""

import json
from pathlib import Path

from ingest.extractors.tables import Cell, Table, read_tables
from ingest.parsers.quality import Word

PAGES = Path(__file__).parent / "data" / "tables"
BLANK = Cell("blank")


def tables(page: str) -> list[Table]:
    data = json.loads((PAGES / f"{page}.json").read_text())
    return read_tables([Word(*word) for word in data["words"]], data["shape"])


def numbers(*texts: str) -> list[Cell]:
    return [Cell("number", text) for text in texts]


def row(table: Table, label: str) -> list[Cell]:
    [cells] = [row.cells for row in table.rows if row.label == label]
    return cells


def test_infosys_segments_do_not_mix_with_the_cash_flow_above() -> None:
    cash_flow, segments = tables("infy_q2fy26_p15")

    assert row(cash_flow, "Profit for the period") == numbers("14,300", "12,890")
    # Half-year 86,769 is column 4; the full year, 162,990, is column 6.
    revenue = numbers("44,490", "42,279", "40,986", "86,769", "80,300", "162,990")
    assert row(segments, "Net revenue from operations") == revenue
    assert row(segments, "Less: Inter-segment revenue") == [Cell("dash", "-")] * 6


def test_reliance_results_keep_unreadable_and_blank_cells() -> None:
    [table] = tables("reliance_q4fy26_p28")

    label = "Changes in Inventories of Finished Goods, Work-in- Progress and Stock-in-Trade"
    assert row(table, label) == numbers("(1,734)", "(2,664)", "(995)", "(6,750)", "(10,679)")
    [cells] = [r.cells for r in table.rows if "Iterms that will not" in r.label]  # misread "Items"
    assert cells[:3] == [
        Cell("number", "(316)"),
        Cell("unreadable", "[unreadable]"),  # (53) on the page
        Cell("number", "267"),
    ]
    equity = row(table, "Other Equity excluding Revaluation Reserve")
    assert equity == [BLANK] * 3 + numbers("552,703", "529,555")
    assert row(table, "a) Basic (in ₹)") == numbers("5.48", "6.94", "8.29", "32.40", "26.06")


def test_hdfc_tilted_scan_keeps_rows_and_blank_columns() -> None:
    [table] = tables("hdfcbank_q2fy26_p1")

    reserves = row(table, "16 Reserves excluding revaluation reserves")
    assert reserves == [BLANK] * 5 + numbers("496854.21")
    assert row(table, "5 Operating expenses (i)+(ii)") == numbers(
        "17977.92", "17433.84", "16890.89", "35411.76", "33511.50", "68174.89"
    )
    assert row(table, "9 Exceptional items") == []  # its dashes are too faint for the OCR


def test_reliance_cash_flow_keeps_the_column_when_the_dash_is_lost() -> None:
    [table] = tables("reliance_q2fy26_p25")

    assert row(table, "Net Proceeds from Rights Issue") == [BLANK, *numbers("13")]
    assert len(table.columns) == 2


def test_reliance_spread_is_two_pages_and_a_dash_is_not_a_minus() -> None:
    liabilities, gearing, fair_value = tables("reliance_fy25_p126")

    assert row(liabilities, "(i) Investments") == numbers("3,895", "4,466")
    assert row(gearing, "Gross Debt") == numbers("3,47,530", "3,24,622")
    dashes = [Cell("dash", "-")] * 3
    borrowings = numbers("3,47,530") + dashes + numbers("3,24,622") + dashes
    assert row(fair_value, "Borrowings") == borrowings


def test_no_page_has_two_values_in_one_cell() -> None:
    cells = [
        cell
        for page in PAGES.glob("*.json")
        for table in tables(page.stem)
        for row in table.rows
        for cell in row.cells
    ]
    assert len(cells) > 500
    assert not [cell for cell in cells if cell.kind == "conflict"]


def line(y: float, *words: tuple[str, float, float]) -> list[Word]:
    return [Word(text, x0, y, x1, y + 0.01) for text, x0, x1 in words]


def test_two_values_in_one_place_are_a_conflict_not_a_choice() -> None:
    words = [
        *line(0.10, ("Tax", 0.1, 0.15), ("10", 0.50, 0.52), ("12", 0.55, 0.57), ("20", 0.8, 0.82)),
        *line(0.12, ("Profit", 0.1, 0.15), ("1,000,000", 0.49, 0.58), ("30", 0.8, 0.82)),
    ]
    [table] = read_tables(words, 1.4)

    assert row(table, "Tax") == [Cell("conflict", "10 12"), Cell("number", "20")]


def test_a_page_without_numbers_has_no_tables() -> None:
    assert read_tables(line(0.1, ("Notes", 0.1, 0.2)), 1.4) == []
