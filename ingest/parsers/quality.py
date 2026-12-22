"""Find and repair bad numbers in page text. Pure functions; ADR 0005 has the reasons."""

import re
from collections.abc import Iterable
from typing import NamedTuple

UNREADABLE = "[unreadable]"

# Some fonts (TCS annual reports) map digits, % and ₹ to unrelated letters. The ten digits are
# consecutive characters, U+03EC to U+03F5. None of these occur in English filings.
REPAIRS = {0x3EC + i: str(i) for i in range(10)} | {ord("й"): "%", ord("༤"): "₹"}
LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl"}

# Western (1,234,567) or Indian (12,34,567 and 1353,24,72,634) grouping, or none.
WELL_FORMED = re.compile(
    r"(\d{1,3}(,\d{3})+|\d{1,2}(,\d{2})*,\d{3}|\d+(,\d{2}){2},\d{3}|\d+)(\.\d+)?"
)
DATE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{2,4}")
# A run of digits and separators, with the brackets that make it negative.
NUMBER_RUN = re.compile(r"\(?\d(?:[\d.,]*\d)?%?\)?")


class Word(NamedTuple):
    """A word and its box, as fractions of the page from the top left."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def parse_number(run: str) -> str | None:
    """Plain digits, negative if in brackets; None if badly formed or ambiguous."""
    body = run.strip("()%")
    if DATE.fullmatch(body):
        return body
    # Three decimals is ambiguous on a scan: 1,467 is easily read as 1.467, even by two engines.
    if not WELL_FORMED.fullmatch(body) or re.search(r"\.\d{3}$", body):
        return None
    negative = run.startswith("(") or run.endswith(")")
    return ("-" if negative else "") + body.replace(",", "")


def has_foreign_letter(word: str) -> bool:
    """English filings have none, so one is a misread or badly mapped character."""
    return any(
        char.isalpha() and not char.isascii() and ord(char) not in LIGATURES and char not in "µμ"
        for char in word
    )


def is_garbled(word: str) -> bool:
    """True for "1,5ϰ6" and "82й": a letter that does not belong next to digits."""
    if any(ord(char) in REPAIRS for char in word):
        return True
    return has_foreign_letter(word) and any(char.isdigit() for char in word)


def is_malformed(word: str) -> bool:
    """True for "42145,54" and "1.071,174", but not for a date such as "31,2024"."""
    body = word.strip("()[]{}₹`%*#^@+-–:;.,")
    if "," not in body or not re.fullmatch(r"[\d.,]+", body):
        return False
    return not WELL_FORMED.fullmatch(body) and not re.fullmatch(r"\d{1,2},(19|20)\d\d", body)


def same_place(a: Word, b: Word) -> bool:
    width = min(a.x1, b.x1) - max(a.x0, b.x0)
    height = min(a.y1, b.y1) - max(a.y0, b.y0)
    return width > 0.5 * min(a.x1 - a.x0, b.x1 - b.x0) and height > 0.4 * min(
        a.y1 - a.y0, b.y1 - b.y0
    )


def number_runs(word: Word) -> list[tuple[re.Match[str], Word]]:
    """Each number inside a word, with its share of the word's box."""
    step = (word.x1 - word.x0) / max(1, len(word.text))
    return [
        (
            match,
            Word(
                match[0],
                word.x0 + match.start() * step,
                word.y0,
                word.x0 + match.end() * step,
                word.y1,
            ),
        )
        for match in NUMBER_RUN.finditer(word.text)
    ]


def confirm_numbers(words: Iterable[Word], others: Iterable[Word]) -> tuple[list[Word], int]:
    """Keep a number only if another reading has the same value in the same place.

    Returns the words, with "[unreadable]" for every other number, and how many were replaced.
    """
    readings: dict[str, list[Word]] = {}
    for other in others:
        for match, run in number_runs(other):
            # "2152.7ą" lost a digit to a stray letter, so it cannot confirm 2152.7.
            after = other.text[match.end() : match.end() + 1]
            if (value := parse_number(run.text)) and (not after or after.isascii()):
                readings.setdefault(value, []).append(run)

    result, replaced = [], 0
    for word in words:
        text = word.text
        for match, run in reversed(number_runs(word)):
            value = parse_number(run.text)
            if value is None or not any(same_place(run, r) for r in readings.get(value, [])):
                text = text[: match.start()] + UNREADABLE + text[match.end() :]
                replaced += 1
        result.append(word._replace(text=text))
    return result, replaced
