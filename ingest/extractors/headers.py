"""The period of each column, and the basis and unit of a table, from what is printed above it.

Nothing is assumed: what the page does not say, or says in two ways, is reported as a problem.
"""

import re
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import NamedTuple

from ingest.extractors.tables import Table, groups, rows_of
from ingest.parsers.quality import UNREADABLE, Word

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH = rf"(?P<month>{'|'.join(MONTHS)})(uary|ruary|ch|il|e|y|ust|t|tember|ober|ember)?(?![a-z])"
DATES = [
    re.compile(rf"{MONTH}\s*(?P<day>\d{{1,2}}),?\s*(?P<year>20\d\d)\b"),  # March 31, 2026
    re.compile(rf"((?P<day>\d{{1,2}})\s*(st|th)?)?\s*{MONTH}\s*,?\s*(?P<year>20\d\d)\b"),
    # 31st Mar'26 and 31Mar26. After a space, two digits could be the day: "March 31".
    re.compile(rf"((?P<day>\d{{1,2}})\s*(st|th)?)?\s*{MONTH}['’]?(?P<year>\d\d)\b"),
    re.compile(r"\b(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>20\d\d)\b"),  # 31.03.2026
]
FISCAL_YEAR = re.compile(r"\b(20\d\d)-(\d\d)\b")  # 2025-26

# The label for each length, by the month it ends in. Each match is taken out of the text before
# the next is tried, because "half year" contains "year".
FULL_YEAR = {3: "FY"}
LENGTHS = [
    (re.compile(r"half[\s-]*year|six months"), {9: "H1"}),
    (re.compile(r"nine months"), {12: "9M"}),
    (re.compile(r"quarter|three months"), {6: "Q1", 9: "Q2", 12: "Q3", 3: "Q4"}),
    (re.compile(r"year"), FULL_YEAR),
    # A balance on one day (ADR 0003): 31 March is FY.
    (re.compile(r"\bas (at|on)\b"), {3: "FY", 6: "Q1", 9: "Q2", 12: "Q3"}),
]

BASIS = re.compile(r"consolidated|standalone", re.I)
RUNNING_HEADING = 0.1  # the top of the page, where a statement may be named instead
# In brackets, so that an amount in a sentence is not taken for the unit of the table.
UNIT = re.compile(r"\([^()\d]{0,8}(crore|lakh|million|billion|['‘’]000|thousand)s?\b[^()]*\)", re.I)
OTHER_CURRENCY = re.compile(r"[$€£]|\busd\b", re.I)


class Period(NamedTuple):
    fiscal_year: int  # the year it ends in: FY25 = 2025
    period: str
    end: date


@dataclass
class Header:
    headings: list[str]  # everything printed above each column
    periods: list[Period | None]
    basis: str | None  # consolidated or standalone
    scale: str | None  # crore, lakh, thousand, ...
    unit: str | None  # as printed: "(₹ in crore)"
    sections: list[str]  # headings between the header and the first row, such as "Income"
    problems: list[str]


def read_header(table: Table, page: list[Word], shape: float) -> Header:
    height = median(word.y1 - word.y0 for word in table.header) if table.header else 0
    lines = [sorted(row, key=lambda word: word.x0) for row in rows_of(table.header, height)]
    parts: list[list[str]] = [[] for _ in table.columns]
    sections: list[str] = []
    for line in lines:
        placed = place(list(groups(line, 0.8 * height * shape)), table.columns)
        # Everything after the last line of column headings belongs to the rows.
        sections = [] if placed else [*sections, as_text(line)]
        for segment, (first, last) in placed:
            for column in range(first, last + 1):
                parts[column].append(as_text(segment))
    headings = [" ".join(part) for part in parts]
    periods = [parse_period(heading) for heading in headings]

    title = " ".join(map(as_text, lines))
    top = as_text([word for word in page if word.y1 < RUNNING_HEADING])
    basis = only(BASIS.findall(title) or BASIS.findall(top))
    scale, unit = parse_unit(title)

    problems = [
        f"no period: {heading!r}"
        for heading, period in zip(headings, periods, strict=True)
        if period is None
    ]
    problems += ["no basis"] * (basis is None) + ["no unit"] * (scale is None)
    return Header(headings, periods, basis, scale, unit, sections, problems)


def as_text(words: list[Word]) -> str:
    return " ".join(word.text for word in words)


def only(found: list[str]) -> str | None:
    """The one thing found, in lower case; None if there is nothing or a contradiction."""
    different = {text.lower() for text in found}
    return different.pop() if len(different) == 1 else None


def parse_unit(title: str) -> tuple[str | None, str | None]:
    """The scale, and the unit as printed. Scans often lose the ₹ sign, so it is not required."""
    found = list(UNIT.finditer(title))
    scale = only([match[1] for match in found])
    if scale is None or any(OTHER_CURRENCY.search(match[0]) for match in found):
        return None, None
    return "thousand" if scale.endswith("000") else scale, found[-1][0]


def place(
    segments: list[list[Word]], columns: list[tuple[float, float]]
) -> list[tuple[list[Word], tuple[int, int]]]:
    """Which columns each piece of a header line stands over.

    "Quarter ended" over three columns is centred on the three. Values are aligned to the right,
    so a column reaches from the right edge of the one before it to its own.
    """
    edges = [right for _, right in columns]
    pitch = median(b - a for a, b in zip(edges, edges[1:], strict=False))
    slots = list(zip([edges[0] - pitch, *edges], edges, strict=False))
    slack = 0.2 * pitch

    def fits(segment: list[Word], first: int, last: int) -> bool:
        left, right = segment[0].x0, segment[-1].x1
        start, end = slots[first][0], slots[last][1]
        if left < start - slack or right > end + slack:
            return False
        return first == last or abs((left + right) / 2 - (start + end) / 2) <= slack

    # Of all ways to place the line from left to right, take the one that uses most pieces, then
    # the one that covers most columns. The other way round, the third year of "2025 2025 2024
    # 2025 2024 2025" could take all six columns, because it is centred over them.
    def best(index: int, free: int) -> tuple[int, list[tuple[list[Word], tuple[int, int]]]]:
        if index == len(segments):
            return 0, []
        options = [best(index + 1, free)]  # this piece is no column heading
        for first in range(free, len(slots)):
            for last in range(first, len(slots)):
                if fits(segments[index], first, last):
                    covered, rest = best(index + 1, last + 1)
                    options.append(
                        (covered + last - first + 1, [(segments[index], (first, last)), *rest])
                    )
        return max(options, key=lambda option: (len(option[1]), option[0]))

    return best(0, 0)[1]


def parse_period(heading: str) -> Period | None:
    """ "Quarter ended September 30, 2025" is Q2 of 2026. None if it is incomplete or unclear."""
    text = heading.lower().replace(UNREADABLE, " ")
    ends = set(dates(text))
    fiscal_years = {match.groups() for match in FISCAL_YEAR.finditer(text)}
    lengths = []
    for pattern, labels in LENGTHS:
        if pattern.search(text):
            lengths.append(labels)
            text = pattern.sub(" ", text)

    if fiscal_years:  # "2024-25" says both the length and the end
        [(first, second), *others] = fiscal_years
        year = int(first) + 1
        if others or ends or year % 100 != int(second) or lengths not in ([], [FULL_YEAR]):
            return None
        return Period(year, "FY", date(year, 3, 31))

    if len(ends) != 1 or len(lengths) != 1:
        return None
    [end], [labels] = ends, lengths
    if end.month not in labels or end.day != monthrange(end.year, end.month)[1]:
        return None
    return Period(end.year + (end.month > 3), labels[end.month], end)


def dates(text: str) -> Iterator[date]:
    """Every date in the text. Without a readable day it is the last one, as in "March 2026".

    LENGTHS then allows only months that end a quarter.
    """
    for pattern in DATES:
        for match in pattern.finditer(text):
            name = match["month"]
            month = int(name) if name.isdigit() else MONTHS.index(name) + 1
            year = 2000 + int(match["year"]) % 100
            if 1 <= month <= 12:
                last = monthrange(year, month)[1]
                day = int(match["day"] or last)
                # An impossible day is a misreading; the first of a month never ends a period.
                yield date(year, month, day if 1 <= day <= last else 1)
