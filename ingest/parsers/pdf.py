"""Turn a PDF into page texts, and record how each text was obtained."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import pymupdf

from ingest.parsers import ocr
from ingest.parsers.quality import (
    LIGATURES,
    REPAIRS,
    UNREADABLE,
    Word,
    confirm_numbers,
    has_foreign_letter,
    is_garbled,
    is_malformed,
)

# Raise this when parsing, OCR or chunking changes: documents are then ingested again.
PARSER_VERSION = "1"

Reader = Callable[[pymupdf.Page], tuple[list[Word], list[Word]]]


@dataclass
class ParsedPage:
    number: int  # position in the PDF, from 1
    text: str
    text_method: str = "embedded"
    issues: list[str] = field(default_factory=list)
    unreadable_numbers: int = 0
    ocr_engine: str | None = None


class Char(NamedTuple):
    text: str
    box: pymupdf.Rect
    size: float  # font size
    start: float  # along the direction of the text, which is upwards in a sideways table
    end: float


def parse_pdf(
    data: bytes, read: Reader = ocr.read, engine: Callable[[], str] = ocr.engine_versions
) -> list[ParsedPage]:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return [parse_page(page, read, engine) for page in document]


def parse_page(page: pymupdf.Page, read: Reader, engine: Callable[[], str]) -> ParsedPage:
    number = page.number + 1
    lines, broken = embedded_lines(page)
    words_found = [word.text for line in lines for word in line]
    if len(as_text(lines)) < 20:
        issue = "no_text"
    elif has_ocr_layer(page):
        issue = "ocr_layer"  # someone else's OCR, of unknown quality
    else:
        garbled = any(map(is_garbled, words_found))
        if garbled or broken:
            issues = ["garbled_digits"] * garbled + ["broken_spacing"] * broken
            return repaired_page(number, lines, issues, read(page)[0], engine())
        issues = ["malformed_number"] if any(map(is_malformed, words_found)) else []
        return ParsedPage(number, tidy(as_text(lines)), issues=issues)

    words, others = read(page)
    if not words:
        # Nothing to read. A short text such as a page number is kept if it was real text.
        if issue == "no_text" and words_found:
            return ParsedPage(number, tidy(as_text(lines)))
        return ParsedPage(number, "", "none", ["blank"])
    confirmed, unreadable = confirm_numbers(words, others)
    # OCR can turn a whole number into a letter: "(3)" was read as "(ε)".
    for index, word in enumerate(confirmed):
        if has_foreign_letter(word.text):
            confirmed[index] = word._replace(text=UNREADABLE)
            unreadable += 1
    return ParsedPage(number, tidy(in_rows(confirmed)), "ocr", [issue], unreadable, engine())


def repaired_page(
    number: int, lines: list[list[Word]], issues: list[str], ocr_words: list[Word], engine: str
) -> ParsedPage:
    """The PDF's own words, with every number checked against OCR."""
    result, unreadable = [], 0
    for line in lines:
        words = [word._replace(text=word.text.translate(REPAIRS)) for word in line]
        # A letter the repair does not know becomes a gap: "1,5щ6" must not turn into "1,5" and "6".
        words = [w._replace(text=UNREADABLE) if is_garbled(w.text) else w for w in words]
        unreadable += sum(word.text == UNREADABLE for word in words)
        confirmed, replaced = confirm_numbers(words, ocr_words)
        unreadable += replaced
        result.append(confirmed)
    return ParsedPage(number, tidy(as_text(result)), "repaired", issues, unreadable, engine)


def has_ocr_layer(page: pymupdf.Page) -> bool:
    """A full-page image with invisible text (text render mode 3) on top."""
    full_page = any(
        abs(pymupdf.Rect(image["bbox"]) & page.rect) > 0.8 * abs(page.rect)
        for image in page.get_image_info()
    )
    return full_page and re.search(rb"\b3 Tr\b", page.read_contents()) is not None


def embedded_lines(page: pymupdf.Page) -> tuple[list[list[Word]], bool]:
    """The PDF's own words, line by line, and whether a number may be split or joined wrongly.

    PyMuPDF's usual text guesses spaces from gaps. In fonts with wrong character widths that
    turns 1,318 into "1, 318", so words are rebuilt here from the position of each character.
    """
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_INHIBIT_SPACES
    lines, doubtful = [], False
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block["lines"]:
            chars = [
                to_char(char, span["size"], line["dir"])
                for span in line["spans"]
                for char in span["chars"]
            ]
            words, doubt = split_line(chars, letter_gap=0.6)
            # Some lines have no space characters at all; their gaps are all there is.
            if any(len(word) > 30 and all(c.text.isalpha() for c in word) for word in words):
                words, doubt = split_line(chars, letter_gap=0.15)
            lines.append([to_word(word, page.rect) for word in words])
            doubtful |= doubt
    return lines, doubtful


def split_line(chars: list[Char], letter_gap: float) -> tuple[list[list[Char]], bool]:
    """Split characters into words; distances are shares of the font size.

    Between digits, the distance from start to start decides, because it does not depend on the
    character widths. In the pilot files it is below 0.78 inside a number and at least 0.85
    between two columns. What falls near the border is reported as doubtful.
    """
    words: list[list[Char]] = []
    doubtful, last = False, None
    for char in chars:
        if char.text.isspace():
            last = None
            continue
        if last is None:
            new_word = True
        else:
            step = (char.start - last.start) / last.size
            gap = (char.start - last.end) / last.size
            if is_digit(last) and is_digit(char):
                # Another font size is another item: 12.6 with footnote 1 is not 12.61.
                other_size = abs(char.size / last.size - 1) > 0.05
                new_word = other_size or not 0 <= step <= 0.8
                doubtful |= not other_size and 0.78 < step < 0.95
            elif last.text in ".," and is_digit(char):
                new_word = step > 0.5 and gap > 0.1
            else:
                new_word = gap > letter_gap
        if new_word:
            words.append([char])
        else:
            words[-1].append(char)
        last = char
    return words, doubtful


def to_char(char: dict[str, Any], size: float, direction: tuple[float, float]) -> Char:
    box = pymupdf.Rect(char["bbox"])
    dx, dy = direction
    x, y = char["origin"]
    end = max(corner.x * dx + corner.y * dy for corner in box.quad)
    return Char(char["c"], box, size, x * dx + y * dy, end)


def is_digit(char: Char) -> bool:
    return char.text.translate(REPAIRS).isdigit()


def to_word(chars: list[Char], page: pymupdf.Rect) -> Word:
    box = pymupdf.Rect(chars[0].box)
    for char in chars:
        box |= char.box
    return Word(
        "".join(char.text for char in chars),
        box.x0 / page.width,
        box.y0 / page.height,
        box.x1 / page.width,
        box.y1 / page.height,
    )


def as_text(lines: list[list[Word]]) -> str:
    return "\n".join(" ".join(word.text for word in line) for line in lines)


def in_rows(words: list[Word]) -> str:
    """OCR words as text, one printed row per line, so table rows stay together."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.y0 + w.y1) / 2):
        middle = (word.y0 + word.y1) / 2
        if (
            rows
            and middle < rows[-1][0].y1
            and middle - (rows[-1][0].y0 + rows[-1][0].y1) / 2 < (0.5 * (word.y1 - word.y0))
        ):
            rows[-1].append(word)
        else:
            rows.append([word])
    return "\n".join(" ".join(w.text for w in sorted(row, key=lambda w: w.x0)) for row in rows)


def tidy(text: str) -> str:
    text = text.translate(LIGATURES).replace("\0", "")  # Postgres text cannot hold NUL
    # Dotted leaders in a contents page would fill a whole chunk.
    return re.sub(r"([.\-_=*])\1{9,}", r"\1\1\1", text)
