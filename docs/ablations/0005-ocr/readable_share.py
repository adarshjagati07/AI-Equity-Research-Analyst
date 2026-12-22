"""Share of numbers that survive the agreement rule on 10 scanned pages without ground truth.

Usage: uv run python docs/ablations/0005-ocr/readable_share.py
"""

import pymupdf

from ingest.manifest import RAW
from ingest.parsers.ocr import read
from ingest.parsers.quality import confirm_numbers, number_runs

PAGES = {
    "RELIANCE_FY2026_Q4_quarterly_results": (16, 21, 31),
    "RELIANCE_FY2026_Q2_quarterly_results": (12, 24),
    "HDFCBANK_FY2026_Q4_quarterly_results": (2, 3, 12),
    "HDFCBANK_FY2026_Q2_quarterly_results": (1, 9),
}
LEFT = 0.35  # the number columns, without row labels


def main() -> None:
    total = kept = 0
    for name, pages in PAGES.items():
        for number in pages:
            page = pymupdf.open(RAW / f"{name}.pdf")[number - 1]
            words, others = read(page)
            words = [word for word in words if word.x0 >= LEFT]
            printed = sum(len(number_runs(word)) for word in words)
            survivors = printed - confirm_numbers(words, others)[1]
            total, kept = total + printed, kept + survivors
            print(f"{name} p{number}: {survivors} of {printed}", flush=True)
    print(f"kept {kept} of {total} ({kept / total:.1%})")


if __name__ == "__main__":
    main()
