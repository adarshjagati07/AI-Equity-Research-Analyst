"""Turn a PDF into page texts, and record how each text was obtained."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median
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
PARSER_VERSION = "2"

# How far the next character usually starts from this one, by font and character.
Steps = dict[tuple[str, str], float]
Reader = Callable[[pymupdf.Page], tuple[list[Word], list[Word]]]


@dataclass
class ParsedPage:
    number: int  # position in the PDF, from 1
    text: str
    text_method: str = "embedded"
    issues: list[str] = field(default_factory=list)
    unreadable_numbers: int = 0
    ocr_engine: str | None = None
    # The words behind the text, with their positions. Tables are read from these (ADR 0006).
    words: list[Word] = field(default_factory=list, repr=False)


class Char(NamedTuple):
    text: str
    box: pymupdf.Rect
    size: float  # font size
    start: float  # along the direction of the text, which is upwards in a sideways table
    end: float
    font: str


def parse_pdf(
    data: bytes, read: Reader = ocr.read, engine: Callable[[], str] = ocr.engine_versions
) -> list[ParsedPage]:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        steps = usual_steps(document)
        return [parse_page(page, steps, read, engine) for page in document]


def parse_page(
    page: pymupdf.Page, steps: Steps, read: Reader, engine: Callable[[], str]
) -> ParsedPage:
    number = page.number + 1
    lines, broken = embedded_lines(page, steps)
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
        return ParsedPage(number, tidy(as_text(lines)), issues=issues, words=sum(lines, []))

    words, others = read(page)
    if not words:
        # Nothing to read. A short text such as a page number is kept if it was real text.
        if issue == "no_text" and words_found:
            return ParsedPage(number, tidy(as_text(lines)), words=sum(lines, []))
        return ParsedPage(number, "", "none", ["blank"])
    confirmed, unreadable = confirm_numbers(words, others)
    # OCR can turn a whole number into a letter: "(3)" was read as "(ε)".
    for index, word in enumerate(confirmed):
        if has_foreign_letter(word.text):
            confirmed[index] = word._replace(text=UNREADABLE)
            unreadable += 1
    return ParsedPage(
        number, tidy(in_rows(confirmed)), "ocr", [issue], unreadable, engine(), confirmed
    )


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
    return ParsedPage(
        number, tidy(as_text(result)), "repaired", issues, unreadable, engine, sum(result, [])
    )


def has_ocr_layer(page: pymupdf.Page) -> bool:
    """A full-page image with invisible text (text render mode 3) on top."""
    full_page = any(
        abs(pymupdf.Rect(image["bbox"]) & page.rect) > 0.8 * abs(page.rect)
        for image in page.get_image_info()
    )
    return full_page and re.search(rb"\b3 Tr\b", page.read_contents()) is not None


def characters(page: pymupdf.Page) -> Iterator[list[Char]]:
    """Every line as characters, read from MuPDF directly.

    PyMuPDF's "rawdict" leaves out a line whose box has no width. In TCS's fonts that is a digit
    on its own, such as the number of a note.
    """
    mupdf = pymupdf.mupdf
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_INHIBIT_SPACES
    text = page.get_textpage(flags=flags)  # a name keeps it in memory; without one, Python crashes
    for block in text.this:
        if block.m_internal.type == mupdf.FZ_STEXT_BLOCK_TEXT:
            for line in block:
                yield [to_char(char.m_internal, line.m_internal.dir) for char in line]


def usual_steps(document: pymupdf.Document) -> Steps:
    """The real width of each character, measured, because some fonts declare wrong widths.

    A low percentile, because after the last letter of a word the step includes the gap.
    """
    seen: dict[tuple[str, str], list[float]] = defaultdict(list)
    for page in document:
        for line in characters(page):
            for last, char in pairwise(line):
                if not last.text.isspace() and not char.text.isspace() and last.size == char.size:
                    seen[last.font, last.text].append((char.start - last.start) / last.size)
    return {key: sorted(s)[len(s) // 10] for key, s in seen.items() if len(s) >= 10}


def embedded_lines(page: pymupdf.Page, steps: Steps) -> tuple[list[list[Word]], bool]:
    """The PDF's own words, line by line, and whether a number may be split or joined wrongly.

    PyMuPDF's usual text guesses spaces from gaps. In fonts with wrong character widths that
    turns 1,318 into "1, 318", so words are rebuilt here from the position of each character.
    """
    lines, doubtful = [], False
    for chars in characters(page):
        words, doubt = split_line(chars, steps)
        lines.append([to_word(word, page.rect) for word in words])
        doubtful |= doubt
    return lines, doubtful


def split_line(chars: list[Char], steps: Steps) -> tuple[list[list[Char]], bool]:
    """Split characters into words; distances are shares of the font size.

    Between digits, the distance from start to start decides, because it does not depend on the
    character widths. In the pilot files it is below 0.78 inside a number and at least 0.85
    between two columns. What falls near the border is reported as doubtful.
    """
    words: list[list[Char]] = []
    doubtful, last = False, None
    # Headings such as "G O V E R N A N C E" have the same extra gap after every letter.
    extras = [e for a, b in pairwise(chars) if (e := extra_gap(a, b, steps)) is not None]
    spacing = max(0, median(extras)) if extras else 0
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
            elif (extra := extra_gap(last, char, steps)) is not None:
                new_word = extra - spacing > 0.15
            else:
                new_word = gap > 0.6
        if new_word:
            words.append([char])
        else:
            words[-1].append(char)
        last = char
    return words, doubtful


def to_char(char: Any, direction: Any) -> Char:
    quad = char.quad
    corners = (quad.ul, quad.ur, quad.ll, quad.lr)
    xs, ys = [corner.x for corner in corners], [corner.y for corner in corners]
    box = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))
    start = char.origin.x * direction.x + char.origin.y * direction.y
    end = quad.ur.x * direction.x + quad.ur.y * direction.y
    font = pymupdf.mupdf.ll_fz_font_name(char.font)
    return Char(chr(char.c), box, char.size, start, end, font)


def extra_gap(last: Char, char: Char, steps: Steps) -> float | None:
    """How much further than usual a letter is from its neighbour; None if that is not known."""
    usual = steps.get((last.font, last.text))
    if usual is None or last.text.isspace() or char.text.isspace():
        return None
    if not (is_letter(last) or is_letter(char)):
        return None
    # Both must be wide: "fi" printed as one sign makes the usual step of "f" too short.
    return min(char.start - last.end, char.start - last.start - usual * last.size) / last.size


def is_digit(char: Char) -> bool:
    return char.text.translate(REPAIRS).isdigit()


def is_letter(char: Char) -> bool:
    """Not the look-alike letters that stand for digits; those must stay in their number."""
    return char.text.translate(LIGATURES).isascii() and char.text.isalpha()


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
