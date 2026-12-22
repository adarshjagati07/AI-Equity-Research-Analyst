# OCR comparison

Evidence for [ADR 0005](../../decisions/0005-ocr.md). Measured on 2026-12-23 on a MacBook Air M5, macOS 27.3.1, with Tesseract 5.5.6, RapidOCR 3.10.1 and Apple Vision.

## Method

- **989 numbers from 8 table pages** of the pilot filings: seven scans and one page with garbled digits (TCS). They were transcribed from the page images, not from OCR output, and are in [truth.csv](truth.csv).
- [check_truth.py](check_truth.py) checks the transcription with the tables' own sums: 887 of the 989 numbers are part of a sum that adds up, and no sum fails.
- **Build set (765 numbers):** used to develop the rule. **Check set (224 numbers):** transcribed and run only after the rule was fixed.
- *Right* means the exact value, including decimals and brackets for negatives. *Wrong* means a well-formed number that is not on the page, including a piece of a split number. Badly formed numbers, and numbers with exactly three decimals, count as unreadable.
- `cleaned` is the page in black and white without shading and table lines.

## Results

| Reading | Build: right | Build: wrong | Check: right | Check: wrong |
|---|---|---|---|---|
| Text already in the PDF | 56.6% | 24 | 32.1% | 0 |
| Tesseract, 300 dpi | 67.7% | 116 | 64.7% | 44 |
| Tesseract, cleaned | 79.2% | 100 | 65.2% | 40 |
| Vision, 200 dpi | 84.7% | 48 | 50.0% | 6 |
| Vision, 300 dpi | 82.7% | 28 | 54.9% | 11 |
| Vision, cleaned | 82.0% | 40 | 78.6% | 11 |
| RapidOCR, 200 dpi | 98.7% | 1 | 97.3% | 2 |
| **RapidOCR, 300 dpi** | **99.1%** | **1** | **97.3%** | **2** |
| RapidOCR, confirmed by Tesseract | 88.6% | 0 | 82.6% | 1 |
| RapidOCR, confirmed by Vision | 96.6% | 0 | 94.6% | 2 |
| **RapidOCR, confirmed by either** | **98.3%** | **0** | **93.3%** | **2** |

"Confirmed" means at least one other reading has the same value at the same position. "Either" uses Vision at 200 and 300 dpi and Tesseract at 300 dpi and cleaned; the Vision row also uses the cleaned page.

On 10 other scanned pages without ground truth, 1,482 of 1,570 numbers (94.4%) were confirmed ([readable_share.py](readable_share.py)).

RapidOCR takes about 4 seconds per page, the others about half a second. All results are in [results.csv](results.csv).

## The two errors that got through

Both are on HDFC Bank's Q4 FY26 results, PDF page 1, a 200 dpi scan where bold 5s look like 6s:

| Printed | Read as | Proof |
|---|---|---|
| 24259.94 | 24269.94 | 27097.80 - 2837.86 = 24259.94 |
| 118558.28 | 118658.28 | 370054.65 - 251496.37 = 118558.28 |

Several engines made the same mistake, because the fault is in the image. Stricter rules (more engines, no disagreement allowed) still let at least one through. The sums catch both.

## Limits

- Eight pages from three companies. The check set is small, and most of it is one page.
- The three-decimal rule was added after two engines both read 1,467 as 1.467 in the build set.
- Vision only runs on macOS.

## Run it

```
brew install tesseract
uv run python docs/ablations/0005-ocr/compare.py
uv run python docs/ablations/0005-ocr/readable_share.py
uv run python docs/ablations/0005-ocr/check_truth.py
```
