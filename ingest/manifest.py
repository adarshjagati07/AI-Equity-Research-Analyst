"""The list of filings in data/manifest.csv, and a check of the PDFs in data/raw/ against it.

Usage: uv run python -m ingest.manifest            report only
       uv run python -m ingest.manifest --update   also record hashes of newly downloaded files
"""

import csv
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "data" / "manifest.csv"
RAW = ROOT / "data" / "raw"

DocType = Literal[
    "annual_report", "quarterly_results", "investor_presentation", "concall_transcript"
]


class Row(BaseModel):
    ticker: str
    doc_type: DocType
    fiscal_year: int = Field(ge=2024, le=2026)  # the year it ends in: FY25 = 2025
    period: Literal["FY", "Q1", "Q2", "Q3", "Q4", "H1", "9M"]
    status: Literal["pending", "downloaded"]
    source_url: str  # "missing" until someone has actually seen the file's URL
    sha256: str
    notes: str

    @model_validator(mode="after")
    def consistent(self) -> "Row":
        if self.source_url != "missing" and not self.source_url.startswith("https://"):
            raise ValueError(f"{self.filename}: source_url must be https:// or 'missing'")
        if self.status == "pending" and self.sha256:
            raise ValueError(f"{self.filename}: a pending row has no hash yet")
        if self.status == "downloaded":
            if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
                raise ValueError(f"{self.filename}: a downloaded row needs its SHA-256")
            if self.source_url == "missing":
                raise ValueError(f"{self.filename}: add the URL the file was downloaded from")
        return self

    @property
    def filename(self) -> str:
        """The name to save the PDF as in data/raw/, e.g. M-M_FY2026_Q4_concall_transcript.pdf."""
        ticker = re.sub(r"[^A-Z0-9]", "-", self.ticker)
        period = "" if self.period == "FY" else f"_{self.period}"
        return f"{ticker}_FY{self.fiscal_year}{period}_{self.doc_type}.pdf"


def load(path: Path = MANIFEST) -> list[Row]:
    with path.open(newline="", encoding="utf-8") as file:
        rows = [Row(**line) for line in csv.DictReader(file)]
    duplicates = [name for name, n in Counter(row.filename for row in rows).items() if n > 1]
    if duplicates:
        raise ValueError(f"listed twice: {duplicates}")
    return rows


def save(rows: list[Row], path: Path = MANIFEST) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(Row.model_fields), lineterminator="\n")
        writer.writeheader()
        writer.writerows(row.model_dump() for row in rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check(rows: list[Row], raw: Path = RAW) -> tuple[list[str], list[str]]:
    """Compare data/raw/ with the manifest. Fills in hashes of new files on the rows passed in.

    Returns (errors, warnings).
    """
    errors, warnings = [], []
    by_name = {row.filename: row for row in rows}
    files = sorted(raw.glob("*")) if raw.exists() else []
    for path in files:
        if path.name.startswith("."):
            continue
        row = by_name.get(path.name)
        if row is None:
            errors.append(f"{path.name}: not in the manifest; check the name in the checklist")
            continue
        # A blocked download often saves an HTML error page under a .pdf name.
        with path.open("rb") as file:
            is_pdf = file.read(5) == b"%PDF-"
        if not is_pdf:
            errors.append(f"{path.name}: not a PDF")
            continue
        digest = sha256(path)
        if row.status == "pending":
            if row.source_url == "missing":
                errors.append(f"{path.name}: add the URL you downloaded it from to the manifest")
                continue
            row.sha256, row.status = digest, "downloaded"
        elif row.sha256 != digest:
            errors.append(f"{path.name}: file changed since it was recorded")
    on_disk = {path.name for path in files}
    warnings += [
        f"{row.filename}: recorded as downloaded but not in {raw}"
        for row in rows
        if row.status == "downloaded" and row.filename not in on_disk
    ]
    hashes = Counter(row.sha256 for row in rows if row.sha256)
    errors += [
        f"the same file is saved under two names ({h[:12]}...)" for h, n in hashes.items() if n > 1
    ]
    return errors, warnings


def main(update: bool) -> int:
    rows = load(MANIFEST)
    before = {row.filename for row in rows if row.status == "downloaded"}
    errors, warnings = check(rows, RAW)
    new = [
        row.filename for row in rows if row.status == "downloaded" and row.filename not in before
    ]
    for line in errors:
        print("ERROR  ", line)
    for line in warnings:
        print("WARNING", line)
    for name in new:
        print("NEW    ", name)
    counts = Counter(row.status for row in rows)
    missing = sum(row.source_url == "missing" for row in rows)
    print(
        f"{counts['downloaded']} downloaded, {counts['pending']} pending, {missing} without a URL"
    )
    if errors:
        return 1
    if new and update:
        save(rows, MANIFEST)
        print(f"Recorded {len(new)} new file(s) in {MANIFEST.relative_to(ROOT)}.")
    elif new:
        print("Run again with --update to record them.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--update" in sys.argv[1:]))
