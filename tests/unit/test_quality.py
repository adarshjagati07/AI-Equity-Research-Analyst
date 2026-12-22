import pytest

from ingest.parsers.quality import (
    REPAIRS,
    Word,
    confirm_numbers,
    is_garbled,
    is_malformed,
    parse_number,
)


def word(text: str, x: float = 0.5, y: float = 0.5) -> Word:
    return Word(text, x, y, x + 0.1, y + 0.02)


# Real strings from the pilot filings.
@pytest.mark.parametrize("text", ["1,5ϰ6", "82й", "202ϰ", "Ϭ", "1,5щ6", "2152.7ął"])
def test_garbled(text: str) -> None:
    assert is_garbled(text)


@pytest.mark.parametrize(
    "text", ["1,546", "82%", "₹1,546", "10(a)", "FY25", "ﬁve2", "10µm", "café"]
)
def test_not_garbled(text: str) -> None:
    assert not is_garbled(text)


def test_repair_restores_digits() -> None:
    assert "1,5ϰ6 Ϭϭ 82й ༤2".translate(REPAIRS) == "1,546 01 82% ₹2"


@pytest.mark.parametrize("text", ["42145,54", "1.071,174", "(5,.740)", "258,88", "18,4.56"])
def test_malformed(text: str) -> None:
    assert is_malformed(text)


@pytest.mark.parametrize(
    "text",
    ["42,145.54", "1,23,011", "414,16,11,738", "1353,24,72,634", "31,2024", "2024-25,", "3.474"],
)
def test_not_malformed(text: str) -> None:
    assert not is_malformed(text)


@pytest.mark.parametrize(
    ("printed", "value"),
    [
        ("1,071,174", "1071174"),
        ("1,23,011", "123011"),
        ("(15,124)", "-15124"),
        ("24259.94", "24259.94"),
        ("19.71%", "19.71"),
        ("31.03.2026", "31.03.2026"),
        ("1.467", None),  # 1,467 or 1.467? A scan cannot tell.
        ("42145,54", None),
    ],
)
def test_parse_number(printed: str, value: str | None) -> None:
    assert parse_number(printed) == value


def test_number_is_kept_when_another_reading_agrees() -> None:
    assert confirm_numbers([word("1,546")], [word("1546")]) == ([word("1,546")], 0)


@pytest.mark.parametrize(
    "other",
    [
        word("1,646"),  # another value
        word("(1,546)"),  # another sign
        word("1,546", y=0.8),  # the same value elsewhere on the page
        word("1,546ą"),  # a stray letter may hide a lost digit
    ],
)
def test_number_is_replaced_without_agreement(other: Word) -> None:
    assert confirm_numbers([word("1,546")], [other]) == ([word("[unreadable]")], 1)


def test_number_that_nobody_else_read_is_replaced() -> None:
    assert confirm_numbers([word("1,546"), word("Profit")], []) == (
        [word("[unreadable]"), word("Profit")],
        1,
    )


def test_two_engines_agreeing_on_an_ambiguous_number_is_not_enough() -> None:
    assert confirm_numbers([word("1.467")], [word("1.467")])[1] == 1


def test_only_the_number_inside_a_word_is_replaced() -> None:
    assert confirm_numbers([word("FY26:")], [])[0][0].text == "FY[unreadable]:"
