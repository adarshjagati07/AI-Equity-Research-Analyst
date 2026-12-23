"""Rebuild tables from the position of each word on the page. ADR 0006 has the reasons.

The order of the text in a PDF is not the order on the page, and a blank cell leaves no trace in
it. Here a value belongs to the column it is printed under, and an empty cell stays empty.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median
from typing import NamedTuple

from ingest.parsers.quality import LIGATURES, NUMBER_RUN, UNREADABLE, Word

DASH = re.compile(r"[-–—_]+[#*^@]*|nil", re.IGNORECASE)
# "2025" and "30.09.2025" head a column; an amount of that size would be printed as 2,025.
YEAR_OR_DATE = re.compile(r"(\d{1,2}\.\d{1,2}\.)?(19|20)\d\d")


class Cell(NamedTuple):
    kind: str  # number, dash, unreadable, blank, or conflict (two values in one place)
    text: str = ""


@dataclass
class Row:
    label: str
    cells: list[Cell]  # one for each column, or none at all for a heading


@dataclass
class Table:
    header: list[Word]  # everything printed between the table above and the first row
    columns: list[tuple[float, float]]  # left and right edge
    rows: list[Row]


@dataclass
class Line:
    """One printed line: label words on the left, values on the right."""

    label: list[Word] = field(default_factory=list)
    values: list[Word] = field(default_factory=list)
    others: list[Word] = field(default_factory=list)  # header, title or running text


def read_tables(words: list[Word], shape: float) -> list[Table]:
    """The tables on a page, top to bottom. `shape` is the page's height divided by its width."""
    words = [word._replace(text=word.text.translate(LIGATURES)) for word in words]
    numbers = [word for word in words if is_value(word)]
    if not numbers:
        return []
    height = median(word.y1 - word.y0 for word in numbers)
    words = straighten(words, height)
    gap = 0.8 * height * shape  # wider than the space between two words
    tables = []
    for part in halves(words, height, gap):
        tables += split_tables(to_lines(part, height, gap))
    return tables


def is_value(word: Word) -> bool:
    return kind(word) != "text"


def kind(word: Word) -> str:
    if NUMBER_RUN.fullmatch(word.text):
        return "number"
    if DASH.fullmatch(word.text):
        return "dash"
    if UNREADABLE in word.text and not re.search(r"\w", word.text.replace(UNREADABLE, "")):
        return "unreadable"
    return "text"


def middle(word: Word) -> float:
    return (word.y0 + word.y1) / 2


def straighten(words: list[Word], height: float) -> list[Word]:
    """Undo the tilt of a scan, measured from each value to the next one on its right."""
    values = sorted((word for word in words if is_value(word)), key=lambda word: word.x0)
    slopes = []
    for index, word in enumerate(values):
        for other in values[index + 1 :]:
            if other.x0 > word.x1 and abs(middle(other) - middle(word)) < height / 2:
                slopes.append((middle(other) - middle(word)) / (other.x1 - word.x1))
                break
    tilt = median(slopes) if slopes else 0
    return [
        word._replace(y0=word.y0 - tilt * word.x1, y1=word.y1 - tilt * word.x1) for word in words
    ]


def halves(words: list[Word], height: float, gap: float) -> list[list[Word]]:
    """Two pages printed side by side, as in Reliance's annual reports, are read one by one."""
    if any(word.x0 < 0.5 < word.x1 for word in words):
        return [words]
    left = [word for word in words if word.x1 <= 0.5]
    right = [word for word in words if word.x0 >= 0.5]
    # In a single table the right half has only values. Labels there mean a second page.
    lines = [line for line in to_lines(right, height, gap) if line.values]
    if left and sum(bool(line.label) for line in lines) > len(lines) / 2:
        return [left, right]
    return [words]


def to_lines(words: list[Word], height: float, gap: float) -> list[Line]:
    return join_labels([to_line(row, gap) for row in rows_of(words, height)])


def rows_of(words: list[Word], height: float) -> list[list[Word]]:
    rows: list[list[Word]] = []
    for word in sorted(words, key=middle):
        if rows and middle(word) - median(map(middle, rows[-1])) < 0.35 * height:
            rows[-1].append(word)
        else:
            rows.append([word])
    return rows


def to_line(words: list[Word], gap: float) -> Line:
    """Values stand alone; a number next to other words, as in "(Refer note 13)", is text."""
    line = Line()
    for group in groups(sorted(words, key=lambda word: word.x0), gap):
        if all(map(is_value, group)):
            line.values += group
        elif line.label and line.values:
            line.others += group
        else:
            # What stands before the label is its number in the list: "10 Profit before tax".
            line.label, line.values = [*line.label, *line.values, *group], []
    if line.values and all(YEAR_OR_DATE.fullmatch(word.text) for word in line.values):
        line.others, line.values = [*line.others, *line.values], []
    return line


def groups(words: list[Word], gap: float) -> Iterator[list[Word]]:
    group = words[:1]
    for last, word in pairwise(words):
        if word.x0 - last.x1 > gap:
            yield group
            group = []
        group.append(word)
    yield group


def join_labels(lines: list[Line]) -> list[Line]:
    """A label of two lines has its values printed halfway between them."""

    def level(line: Line) -> float:
        return median(map(middle, line.values or line.label))

    steps = [level(b) - level(a) for a, b in pairwise(line for line in lines if line.values)]
    near = 0.65 * median(steps) if steps else 0.0  # half a row away, so not a row of its own
    parts: dict[int, list[Word]] = {}
    for index, line in enumerate(lines):
        if line.values or line.others:
            continue
        rows = [i for i in (index - 1, index + 1) if 0 <= i < len(lines) and lines[i].values]
        row = min(rows, key=lambda i: abs(level(lines[i]) - level(line)), default=None)
        if row is not None and abs(level(lines[row]) - level(line)) < near:
            parts.setdefault(row, []).extend(line.label)
            line.label = []
    for index, words in parts.items():
        line, start = lines[index], min(word.x0 for word in words)
        # A list number on the same line as the values: "IV" beside "Income tax relating to".
        first = [word for word in line.label + line.values if word.x1 <= start]
        rest = [word for word in line.label if word.x1 > start]
        above = [word for word in words if middle(word) < level(line)]
        below = [word for word in words if middle(word) >= level(line)]
        line.label = first + above + rest + below
        line.values = [word for word in line.values if word.x1 > start]
    return [line for line in lines if line.label or line.values or line.others]


def split_tables(lines: list[Line]) -> list[Table]:
    """Text printed over the columns ends a table and heads the next one."""
    tables: list[Table] = []
    header: list[Word] = []
    body: list[Line] = []

    def finish() -> None:
        nonlocal header, body
        if sum(bool(line.values) for line in body) >= 2:
            tables.append(to_table(header, body))
            header = []
        else:
            header += [word for line in body for word in line.label + line.values]
        body = []

    for line in lines:
        left = min((word.x0 for other in body for word in other.values), default=0.0)
        if line.others or (not line.values and any(word.x1 > left for word in line.label)):
            finish()
            header += line.label + line.others + line.values
        else:
            body.append(line)
    finish()
    return [table for table in tables if len(table.columns) >= 2]


def to_table(header: list[Word], lines: list[Line]) -> Table:
    lines = [strays_to_label(line, lines) for line in lines]
    # Values of one column overlap from left to right; those of two columns do not.
    columns: list[tuple[float, float]] = []
    for word in sorted((word for line in lines for word in line.values), key=lambda w: w.x0):
        if columns and word.x0 < columns[-1][1]:
            columns[-1] = (columns[-1][0], max(columns[-1][1], word.x1))
        else:
            columns.append((word.x0, word.x1))
    rows = []
    for line in lines:
        label = " ".join(word.text for word in line.label)
        cells = [to_cell([w for w in line.values if x0 <= w.x0 < x1]) for x0, x1 in columns]
        rows.append(Row(label, cells if line.values else []))
    return Table(header, columns, rows)


def strays_to_label(line: Line, lines: list[Line]) -> Line:
    """A number printed where other rows have their label, such as a footnote, is no value."""
    ends = [max(word.x1 for word in other.label) for other in lines if other.label and other.values]
    if not ends:
        return line
    strays = [word for word in line.values if sum(end > word.x0 for end in ends) > len(ends) / 2]
    return Line(strays + line.label, [word for word in line.values if word not in strays])


def to_cell(words: list[Word]) -> Cell:
    if not words:
        return Cell("blank")
    if len(words) > 1:
        return Cell("conflict", " ".join(word.text for word in words))
    return Cell(kind(words[0]), words[0].text)
