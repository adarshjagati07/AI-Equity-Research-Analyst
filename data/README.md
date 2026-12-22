# Data

[manifest.csv](manifest.csv) lists all 160 filings in the corpus: 20 companies, 8 documents each. [ADR 0004](../docs/decisions/0004-data-manifest.md) explains the choice.

| Column | Meaning |
|---|---|
| `ticker`, `doc_type`, `fiscal_year`, `period` | Which document. `fiscal_year` is the year it ends in: FY26 = 2026 |
| `status` | `pending` until the file is in `raw/`, then `downloaded` |
| `source_url` | Where it was downloaded from, or `missing` if no one has found it yet |
| `sha256` | Recorded when the file is downloaded |
| `notes` | Which version to take, or where to look for a missing URL |

To add files:

1. Download each PDF by hand and save it in `raw/` under the name the checklist gives, for example `TCS_FY2026_annual_report.pdf`. For a `missing` row, also put the URL you used into `source_url`.
2. Run `uv run python -m ingest.manifest` to check the files.
3. Run `uv run python -m ingest.manifest --update` to record their hashes.

The PDFs in `raw/` and the files in `processed/` are not committed.
