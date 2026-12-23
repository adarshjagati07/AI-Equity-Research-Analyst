"""Compare local OCR engines on numbers from real pilot pages (ADR 0005).

Usage: uv run python docs/ablations/0005-ocr/compare.py
Needs the pilot PDFs in data/raw/, macOS, and `brew install tesseract`.
It tests the code in ingest/parsers/, so the results describe what ingestion really does.
"""

import csv
import tempfile
import time
from collections import Counter
from pathlib import Path

import pymupdf

from ingest.manifest import RAW
from ingest.parsers.ocr import cleaned, rapidocr, tesseract, vision
from ingest.parsers.pdf import embedded_lines, usual_steps
from ingest.parsers.quality import DATE, REPAIRS, Word, confirm_numbers, number_runs, parse_number

HERE = Path(__file__).parent
# Where the transcribed numbers sit: left, top, bottom as fractions of the page.
REGIONS = {
    ("build", "RELIANCE_FY2026_Q4_quarterly_results", 14): (0.41, 0.239, 0.776),
    ("build", "RELIANCE_FY2026_Q4_quarterly_results", 28): (0.40, 0.163, 0.4265),
    ("build", "RELIANCE_FY2026_Q2_quarterly_results", 10): (0.385, 0.206, 0.530),
    ("build", "HDFCBANK_FY2026_Q4_quarterly_results", 11): (0.50, 0.247, 0.74),
    ("build", "HDFCBANK_FY2026_Q4_quarterly_results", 13): (0.77, 0.197, 0.93),
    ("build", "HDFCBANK_FY2026_Q2_quarterly_results", 8): (0.445, 0.245, 0.512),
    ("build", "TCS_FY2025_annual_report", 180): (0.655, 0.152, 0.488),
    # Transcribed and run only after the rule below was fixed.
    ("check", "RELIANCE_FY2026_Q2_quarterly_results", 10): (0.385, 0.541, 0.803),
    ("check", "HDFCBANK_FY2026_Q4_quarterly_results", 1): (0.46, 0.247, 0.695),
}
# RapidOCR's numbers are kept where at least one of these readings agrees.
CONFIRMERS = {
    "vision": ["vision@200", "vision@300", "vision@cleaned"],
    "tesseract": ["tesseract@200", "tesseract@300", "tesseract@cleaned"],
    "vision, tesseract": ["vision@200", "vision@300", "tesseract@300", "tesseract@cleaned"],
}


def values(words: list[Word], region: tuple[float, float, float]) -> Counter[str]:
    left, top, bottom = region
    inside = [w for w in words if w.x0 >= left and top <= (w.y0 + w.y1) / 2 <= bottom]
    parsed = [parse_number(run.text) for word in inside for _, run in number_runs(word)]
    # truth.csv leaves out the dates in the column headings.
    return Counter(value for value in parsed if value and not DATE.fullmatch(value))


def main() -> None:
    truth: dict[tuple[str, str, int], Counter[str]] = {}
    with (HERE / "truth.csv").open(encoding="utf-8") as file:
        for line in csv.DictReader(file):
            numbers = Counter(parse_number(value) for value in line["values"].split())
            truth.setdefault((line["set"], line["file"], int(line["page"])), Counter()).update(
                numbers
            )

    results = []
    engines = {"tesseract": tesseract, "vision": vision, "rapidocr": rapidocr}
    with tempfile.TemporaryDirectory() as folder:
        for key, region in REGIONS.items():
            document = pymupdf.open(RAW / f"{key[1]}.pdf")
            page = document[key[2] - 1]
            readings = {
                "embedded": [
                    word._replace(text=word.text.translate(REPAIRS))
                    for line in embedded_lines(page, usual_steps(document))[0]
                    for word in line
                ]
            }
            png = Path(folder) / "page.png"
            for dpi in (200, 300):
                page.get_pixmap(dpi=dpi).save(png)
                for name, engine in engines.items():
                    start = time.perf_counter()
                    readings[f"{name}@{dpi}"] = engine(png)
                    seconds = time.perf_counter() - start
                    results.append([*key, f"{name}@{dpi}", "seconds", round(seconds, 2)])
            clean = cleaned(png)  # from the 300 dpi image
            readings["tesseract@cleaned"] = tesseract(clean)
            readings["vision@cleaned"] = vision(clean)
            for label, names in CONFIRMERS.items():
                others = [word for name in names for word in readings[name]]
                kept, _ = confirm_numbers(readings["rapidocr@300"], others)
                readings[f"rapidocr@300 + any of: {label}"] = kept
            # What ingestion does with a page of garbled digits.
            readings["embedded + rapidocr@300"], _ = confirm_numbers(
                readings["embedded"], readings["rapidocr@300"]
            )
            for name, words in readings.items():
                got = values(words, region)
                wrong = sorted((got - truth[key]).elements())
                results.append([*key, name, "right", (got & truth[key]).total()])
                results.append([*key, name, "wrong", len(wrong)])
                results.append([*key, name, "wrong_values", " ".join(wrong)])

    with (HERE / "results.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["set", "file", "page", "reading", "measure", "value"])
        writer.writerows(results)

    names = dict.fromkeys(row[3] for row in results if row[4] == "right")
    for part in ("build", "check"):
        total = sum(counter.total() for key, counter in truth.items() if key[0] == part)
        print(f"\n{part}: {total} numbers\nreading | right | wrong")
        for name in names:
            rows = [row for row in results if row[0] == part and row[3] == name]
            right = sum(row[5] for row in rows if row[4] == "right")
            wrong = sum(row[5] for row in rows if row[4] == "wrong")
            print(f"{name} | {right} ({right / total:.1%}) | {wrong}")
    for name in [f"{engine}@{dpi}" for dpi in (200, 300) for engine in engines]:
        times = [row[5] for row in results if row[3] == name and row[4] == "seconds"]
        print(f"{name}: {sum(times) / len(times):.1f} s per page")


if __name__ == "__main__":
    main()
