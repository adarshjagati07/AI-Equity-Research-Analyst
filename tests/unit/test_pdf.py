import json
import re
from pathlib import Path

import pymupdf

from ingest.parsers.pdf import Char, ParsedPage, in_rows, parse_pdf, split_line, tidy
from ingest.parsers.quality import Word


def pdf(*texts: str, image: bool = False, invisible: bool = False) -> bytes:
    document = pymupdf.open()
    for text in texts:
        page = document.new_page()
        if image:
            pixmap = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 20, 20))
            pixmap.clear_with(255)
            page.insert_image(page.rect, pixmap=pixmap, keep_proportion=False)
        if text:
            page.insert_text((72, 72), text, render_mode=3 if invisible else 0)
    return document.tobytes()


def parse(data: bytes, words: list[Word], others: list[Word]) -> list[ParsedPage]:
    return parse_pdf(data, read=lambda page: (words, others), engine=lambda: "fake 1")


def no_ocr(page: pymupdf.Page) -> tuple[list[Word], list[Word]]:
    raise AssertionError("a good page must not be sent to OCR")


READ = [Word("Profit", 0.1, 0.1, 0.2, 0.12), Word("1,546", 0.5, 0.1, 0.6, 0.12)]


def test_good_text_is_used_as_it_is() -> None:
    pages = parse_pdf(pdf("Net profit was 48,797 crore", "Revenue was 2,55,324 crore"), no_ocr)

    assert [page.number for page in pages] == [1, 2]
    assert pages[0].text.strip() == "Net profit was 48,797 crore"
    assert pages[0].text_method == "embedded"
    assert pages[0].issues == []


def test_malformed_number_is_reported() -> None:
    [page] = parse_pdf(pdf("Net profit was 42145,54 crore"), no_ocr)

    assert page.issues == ["malformed_number"]


def test_scan_is_read_and_unconfirmed_numbers_are_replaced() -> None:
    [good] = parse(pdf("", image=True), READ, READ)
    [bad] = parse(pdf("", image=True), READ, [])

    assert (good.text, good.text_method, good.issues) == ("Profit 1,546", "ocr", ["no_text"])
    assert (good.unreadable_numbers, good.ocr_engine) == (0, "fake 1")
    assert (bad.text, bad.unreadable_numbers) == ("Profit [unreadable]", 1)


def test_number_read_as_a_foreign_letter_is_replaced() -> None:
    words = [Word("(ε)", 0.5, 0.1, 0.6, 0.12)]

    [page] = parse(pdf("", image=True), words, words)

    assert (page.text, page.unreadable_numbers) == ("[unreadable]", 1)


def test_ocr_text_already_in_a_scan_is_ignored() -> None:
    [page] = parse(pdf("Profit was 9,999 crore", image=True, invisible=True), READ, READ)

    assert (page.text, page.issues) == ("Profit 1,546", ["ocr_layer"])


def test_blank_page() -> None:
    [page] = parse(pdf(""), [], [])

    assert (page.text, page.text_method, page.issues) == ("", "none", ["blank"])
    assert page.ocr_engine is None


def garbled_pdf(text: str) -> tuple[bytes, list[Word]]:
    """A page in a font that has the Greek and Coptic letters TCS's digits turn into."""
    document = pymupdf.open()
    page = document.new_page()
    page.insert_htmlbox(page.rect + (50, 50, -50, -50), f"<p>{text}</p>")
    width, height = page.rect.width, page.rect.height
    words = [
        Word(w[4], w[0] / width, w[1] / height, w[2] / width, w[3] / height)
        for w in page.get_text("words")
    ]
    return document.tobytes(), words


def test_garbled_digits_are_repaired_only_if_ocr_agrees() -> None:
    data, boxes = garbled_pdf("Capital work in progress 1,5ϰ6 and 9,376")
    right = [box._replace(text=box.text.replace("ϰ", "4")) for box in boxes]
    wrong = [box._replace(text=box.text.replace("ϰ", "9")) for box in boxes]

    [good], [bad] = parse(data, right, []), parse(data, wrong, [])

    assert good.text == "Capital work in progress 1,546 and 9,376"
    assert (good.text_method, good.issues) == ("repaired", ["garbled_digits"])
    assert bad.text == "Capital work in progress [unreadable] and 9,376"
    assert bad.unreadable_numbers == 1


def test_unknown_letter_in_a_number_is_never_dropped() -> None:
    data, boxes = garbled_pdf("Capital work in progress 1,5щ6 crore")

    [page] = parse(data, boxes, [])

    assert page.text == "Capital work in progress [unreadable] crore"


def test_ocr_words_are_put_back_into_table_rows() -> None:
    words = [
        Word("9,376", 0.8, 0.101, 0.9, 0.12),
        Word("Goodwill", 0.1, 0.13, 0.2, 0.15),
        Word("Plant", 0.1, 0.1, 0.2, 0.12),
        Word("1,832", 0.8, 0.131, 0.9, 0.15),
    ]

    assert in_rows(words) == "Plant 9,376\nGoodwill 1,832"


def test_tidy() -> None:
    assert tidy("ﬁnance\0 " + "." * 60 + " 12") == "finance ... 12"


def line(*parts: tuple[str, float] | tuple[str, float, float]) -> list[Char]:
    """Characters as (text, start, font size); the boxes have no width, as in TCS's fonts."""
    box = pymupdf.Rect()
    return [Char(p[0], box, p[2] if len(p) > 2 else 10, p[1], p[1], "F") for p in parts]


def split(chars: list[Char]) -> tuple[list[str], bool]:
    words, doubtful = split_line(chars, steps={})
    return ["".join(char.text for char in word) for word in words], doubtful


def test_number_in_a_font_with_wrong_widths_stays_whole() -> None:
    chars = line(("1", 0), (",", 5), ("3", 7.5), ("1", 12.5), ("8", 17.5))

    assert split(chars) == (["1,318"], False)


def test_columns_without_a_space_character_are_split() -> None:
    assert split(line(("7", 0), ("1", 11), ("3", 16))) == (["7", "13"], False)


def test_distance_on_the_border_is_doubtful() -> None:
    assert split(line(("7", 0), ("1", 9)))[1]


def test_footnote_mark_is_not_part_of_the_number() -> None:
    chars = line(("1", 0), ("2", 5), (".", 10), ("6", 12.5), ("1", 17.5, 6))

    assert split(chars) == (["12.6", "1"], False)


def test_sideways_table_keeps_its_columns_apart() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((100, 300), "Remuneration of directors", rotate=90)
    page.insert_text((120, 300), "5.41", rotate=90)
    page.insert_text((120, 270), "1,458.66", rotate=90)

    [parsed] = parse_pdf(document.tobytes(), no_ocr)

    assert parsed.text.split()[-2:] == ["5.41", "1,458.66"]


def test_words_without_space_characters_are_separated() -> None:
    """Real case: Infosys Q4 FY26 results, page 22. Gaps are the only sign of a new word."""
    lines = json.loads((Path(__file__).parent / "data/infy_no_spaces.json").read_text())
    document = pymupdf.open()
    page = document.new_page(width=900)
    for row, line in enumerate(lines):
        for char, start in zip(line["text"], line["starts"], strict=True):
            page.insert_text((start, 100 + 12 * row), char, fontsize=9.2)

    # A letter's usual step is learned from ten uses; the real filing has 27 pages for that.
    filler = "Biggest agreement: getting eggs, bigger types of style, your year, eyes, buyers"
    document.new_page().insert_text((50, 50), filler)

    parsed = parse_pdf(document.tobytes(), no_ocr)[0]

    assert (
        re.findall(r"[A-Za-z]+", parsed.text.splitlines()[0])
        == (
            "The Board of Directors in the meeting held on October declared an interim dividend of "
            "per equity share The record date for the payment was October"
        ).split()
    )


def test_letter_with_a_wrong_width_does_not_split_a_word() -> None:
    """In TCS's fonts the "w" of "farewell" ends far too early."""
    chars = line(("e", 0), ("w", 5), ("e", 12.5), ("n", 20), ("o", 25))

    words, _ = split_line(chars, {("F", "e"): 0.5, ("F", "w"): 0.75, ("F", "n"): 0.5})

    assert ["".join(char.text for char in word) for word in words] == ["ewe", "no"]


def test_letter_spaced_heading_stays_in_words() -> None:
    starts = zip("OUR CODE", range(0, 80, 7), strict=False)
    steps = {("F", letter): 0.5 for letter in "OURCDE"}

    words, _ = split_line(line(*starts), steps)

    assert ["".join(char.text for char in word) for word in words] == ["OUR", "CODE"]


def test_digit_without_a_width_is_not_lost() -> None:
    """As in TCS's fonts, where a note number standing alone went missing."""
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((50, 50), "Average age of the directors")
    page.insert_text((50, 90), "8")
    [(font, *_)] = page.get_fonts()
    widths = " ".join("0" if chr(code) == "8" else "500" for code in range(32, 127))
    document.xref_set_key(font, "FirstChar", "32")
    document.xref_set_key(font, "LastChar", "126")
    document.xref_set_key(font, "Widths", f"[{widths}]")

    [parsed] = parse_pdf(document.tobytes(), no_ocr)

    assert parsed.text.split()[-1] == "8"
