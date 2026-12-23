# 0006: Financial facts from tables

- **Status:** accepted; the accuracy is still to be measured
- **Date:** 2026-12-24

## Context

Answers may only quote numbers from `financial_facts`, so M4 has to turn printed tables into facts. Stored page text cannot be used for that. A check of 30 pilot pages by eye found 2 where its order gave a wrong value for a label, and 4 where a lost blank cell or dash made the period or sign unclear.

## Choice

1. **Tables are read from word positions.** A value belongs to the column it is printed under. A cell is a number, a dash, `[unreadable]` or blank, and always keeps its column. Two values in one place are a conflict, never a choice. Stored text is used only to find the page.
2. **No LLM and no paid service reads or produces a number.** Rules in Python do all of it.
3. **Every value needs a row label, a period, a basis and a unit.** If one is missing, the value goes to `review_queue`. When a page does not print "standalone" or "consolidated", only a match with a filing that does can supply it.
4. **A column's period must be confirmed by a different filing** (below).
5. **A value becomes a fact** when its column passed that check and a table sum or another filing confirms the value itself. This covers the stricter rule for `ocr` and `repaired` pages in [ADR 0005](0005-ocr.md). `[unreadable]` is never filled in, even where a sum would give the answer.
6. **Everything else goes to `review_queue`** with its reason.

## First set

The profit and loss statement for FY24, FY25 and FY26, standalone and consolidated, from the 12 annual reports and 8 results filings of the pilot.

| Reliance, TCS, Infosys | HDFC Bank |
|---|---|
| Revenue from operations | Interest earned |
| Other income | Other income |
| Total income | Total income |
| Finance costs | Interest expended |
| Depreciation and amortisation | Operating expenses |
| Total expenses | Net profit |
| Profit before tax | Net profit to owners (consolidated only) |
| Total tax expense | |
| Net profit | |
| Net profit to owners (consolidated only) | |

That is **210 expected facts**: 19 a year for each of the three companies and 13 a year for the bank, over three years.

### Total tax for Reliance and Infosys

They print current and deferred tax in this statement, but no total. That concerns 12 of the 210 facts. For these, Python adds the two printed numbers.

- Both printed values are kept as evidence, with their page.
- The fact is marked as calculated, not printed.
- It is accepted only if profit before tax minus the total equals the printed net profit. Otherwise it goes to `review_queue`.
- The two inputs must be readable, and their column must pass the period check below.

This is the only calculated fact in the first set.

### What a header must say

- **Period:** exactly one length (quarter, half-year, nine months, year, or "as at") and one end date, printed over that column. A year such as "2024-25" says both. An end date that is not the last day of the month, or does not fit the length, gives no period.
- An `[unreadable]` day is accepted only when the month and year are readable and the month is March, June, September or December, because a reported period ends on the last day of one of these. Any other month, or an unreadable month or year, gives no period.
- **Basis:** in the title above the table, or else at the top of the page. A title that names both gives none.
- **Unit:** in brackets above the table. The ₹ sign may be missing, because scans and some fonts lose it. A dollar, euro or pound sign gives no unit.

### Planned, not dropped

| Work | Why it comes later |
|---|---|
| Earnings per share | Bonus issues restate it: Reliance's consolidated FY24 figure is 102.90 in one report and 51.45 in the next. A trend needs one share basis. |
| Bank provisions | HDFC Bank's "Provisions and contingencies" includes tax in the annual report but not in the results filing. |
| Balance sheet and cash flow | Same reader and checks, once the accuracy of the first set is known. |
| Quarters and half-years | They are read, but wait in `review_queue` until a second source confirms their period. |

## Why sums are not enough

If a whole column gets the wrong period, all its sums still add up. The same period in a different filing does not match, though: each annual report reprints the year before, and results filings print full years as well.

- A column passes if at least three of its lines equal the same period, basis and company in another filing.
- A column that matches nothing, or matches another period, sends its **whole table** to review.
- If most lines match and one differs, only that line goes to review, as a possible restatement.
- A wrong basis or unit fails in the same way.

If the two years were swapped in every report, FY25 would get the FY26 values from one report and the FY24 values from another, so the swap shows as a conflict.

**Limit:** this does not work for quarters yet. Q1 and Q2 add up to the half-year even when they are swapped, and the pilot values searched for Q1 and Q3 are printed in only one filing.

## Pass mark, set before measuring

**Zero wrong facts among those accepted, and at least 90% of the expected facts accepted** (189 of 210). Every miss is reported with its reason.

- 60 of the expected facts are drawn at random, spread over companies, years and basis. The developer writes down value and page from the PDF without seeing the extracted value.
- A fact is right only if value, sign, unit, period and basis are all right.
- No error in 60 means a true error rate below about 5%, not zero.
- After a wrong fact, the cause is fixed and a new sample is drawn.
- Columns, basis and units are also swapped on purpose in the real tables, to count how many of these errors the checks catch.

## Adding filings later

A review item that lacked a second filing must become a fact when a later run finds one that confirms it. The run covers all filings of a company, not one at a time. Running it again without new filings changes nothing, and neither case may create duplicates. Step 5 tests both.

## Options considered

- **PyMuPDF's or pdfplumber's table finder.** Both work on the PDF's own characters. Scanned pages have none we trust, and the damaged fonts in two TCS reports would need our repairs first. The reader works on words with positions, which every page has after parsing.
- **An LLM that reads the table.** A misread digit would look as good as a right one.
- **Sorting the stored text by position.** Blank cells would still be lost.

## What would change our mind

- Fewer than 90% of the expected facts are accepted, and the reasons point to the reader and not to the filings.
- Other companies print tables that this reader splits or joins wrongly.
