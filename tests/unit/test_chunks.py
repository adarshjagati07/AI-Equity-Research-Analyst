import re

from ingest.parsers.chunks import split


def tokens(text: str) -> list[int]:
    """One token per run of letters or digits and per sign, as BERT's tokenizer starts out."""
    return [match.start() for match in re.finditer(r"\w+|[^\w\s]", text)]


def test_short_text_is_one_chunk() -> None:
    assert split("Net profit 48,797", tokens("Net profit 48,797")) == ["Net profit 48,797"]


def test_empty_text_has_no_chunks() -> None:
    assert split(" \n", []) == []


def test_chunks_fit_overlap_and_cover_everything() -> None:
    text = " ".join(f"{n},{n:03}" for n in range(100, 400))  # 3 tokens each

    chunks = split(text, tokens(text), size=30, overlap=6)

    assert all(len(tokens(chunk)) <= 30 for chunk in chunks)
    words = [chunk.split() for chunk in chunks]
    assert all(a[-2:] == b[:2] for a, b in zip(words, words[1:], strict=False))
    assert {w for chunk in words for w in chunk} == set(text.split())  # no number is cut


def test_oversized_word_still_makes_progress() -> None:
    text = "a " + "-" * 50 + " b"

    assert split(text, tokens(text), size=10, overlap=2) == ["a", "-" * 50, "b"]
