"""Read a page image with three local OCR engines. ADR 0005 compares them.

Needs macOS (Apple Vision) and `brew install tesseract`.
"""

import csv
import json
import platform
import re
import subprocess
import tempfile
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

import cv2
import pymupdf

from ingest.parsers.quality import Word

SECONDS = 60  # a stuck engine must fail the job, not hold it forever


def _run(*command: str) -> str:
    return subprocess.run(  # noqa: S603
        command, capture_output=True, text=True, check=True, timeout=SECONDS
    ).stdout


def tesseract(png: Path) -> list[Word]:
    output = _run("tesseract", str(png), "-", "--psm", "6", "tsv")
    rows = list(csv.DictReader(output.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))
    width, height = int(rows[0]["width"]), int(rows[0]["height"])
    words = []
    for row in rows:
        if row["text"] and row["text"].strip():
            x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
            box = (x / width, y / height, (x + w) / width, (y + h) / height)
            words.append(Word(row["text"], *box))
    return words


def vision(png: Path) -> list[Word]:
    output = _run("swift", str(Path(__file__).with_name("vision.swift")), str(png))
    return [Word(*word) for word in json.loads(output)]


@lru_cache
def _rapid_engine() -> Any:
    from rapidocr import RapidOCR  # slow to import, and most pages need no OCR

    return RapidOCR(params={"Global.log_level": "error"})


def rapidocr(png: Path) -> list[Word]:
    height, width = cv2.imread(str(png)).shape[:2]
    result = _rapid_engine()(str(png))
    if result.boxes is None:  # an empty page
        return []
    words = []
    for box, line in zip(result.boxes, result.txts, strict=True):
        x0, x1 = min(p[0] for p in box) / width, max(p[0] for p in box) / width
        y0, y1 = min(p[1] for p in box) / height, max(p[1] for p in box) / height
        # It returns lines, so place each word by its share of the characters.
        step = (x1 - x0) / max(1, len(line))
        for match in re.finditer(r"\S+", line):
            words.append(Word(match[0], x0 + match.start() * step, y0, x0 + match.end() * step, y1))
    return words


def cleaned(png: Path) -> Path:
    """Black and white, without shading dots and table lines."""
    gray = cv2.medianBlur(cv2.imread(str(png), cv2.IMREAD_GRAYSCALE), 3)
    ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    for shape in ((1, 120), (120, 1)):
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, shape)
        ink = cv2.subtract(ink, cv2.dilate(cv2.morphologyEx(ink, cv2.MORPH_OPEN, kernel), None))
    target = png.with_name("cleaned.png")
    cv2.imwrite(str(target), 255 - ink)
    return target


def read(page: pymupdf.Page) -> tuple[list[Word], list[Word]]:
    """RapidOCR's words, and the words of the other engines that may confirm its numbers."""
    with tempfile.TemporaryDirectory() as folder:
        low, high = Path(folder) / "200.png", Path(folder) / "300.png"
        page.get_pixmap(dpi=200).save(low)
        page.get_pixmap(dpi=300).save(high)
        main = rapidocr(high)
        if not main:
            return [], []
        others = [*vision(low), *vision(high), *tesseract(high), *tesseract(cleaned(high))]
        return main, others


@lru_cache
def engine_versions() -> str:
    return (
        f"rapidocr {version('rapidocr')}; vision macOS {platform.mac_ver()[0]}; "
        + _run("tesseract", "--version").splitlines()[0]
    )
