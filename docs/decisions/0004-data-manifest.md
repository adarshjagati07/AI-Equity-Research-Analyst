# 0004: Filings in the corpus and how they are collected

- **Status:** accepted
- **Date:** 2026-12-22

## Context

The corpus is about 160 filings from 20 Nifty 50 companies over FY24 to FY26. It must support five kinds of golden-set questions: numeric, trend, narrative, comparative and unanswerable. Anyone should be able to rebuild it from the public repo, without the repo holding the PDFs.

## Companies

From the official Nifty 50 list, checked on 2026-12-22. They cover 14 sectors and include two banks, so bank-specific metrics are needed but stay small.

| Sector | Companies |
|---|---|
| Energy and conglomerate | Reliance Industries |
| IT | TCS, Infosys |
| Banks | HDFC Bank, ICICI Bank |
| FMCG | Hindustan Unilever, ITC |
| Auto | Maruti Suzuki, Mahindra & Mahindra |
| Pharma | Sun Pharma, Dr. Reddy's |
| Metals | Tata Steel |
| Cement | UltraTech Cement |
| Capital goods | Larsen & Toubro |
| Telecom | Bharti Airtel |
| Power (government-owned) | Power Grid |
| Consumer durables | Asian Paints, Titan |
| Consumer services | Eternal (formerly Zomato) |
| Aviation | InterGlobe Aviation (IndiGo) |

Left out:
- Insurers, because their accounts use a different format.
- Non-bank lenders, which would need a third set of metrics.
- Companies whose structure changed a lot within FY24 to FY26, such as Tata Motors after its demerger.

ITC stays in on purpose: the hotels demerger gives real restated figures to test.

The list lives in `db/seed/companies.csv`, with other names in `db/seed/company_aliases.csv`.

## Documents: the same eight for every company

| Type | Periods | Count |
|---|---|---|
| Annual report | FY24, FY25, FY26 | 60 |
| Quarterly results | Q2 FY26, Q4 FY26 | 40 |
| Earnings call transcript | Q4 FY25, Q4 FY26 | 40 |
| Investor presentation | Q4 FY26 | 20 |

### How the mix supports each question type

- **Numeric:** the annual reports give audited yearly figures. Each results file also prints earlier periods, so Q2 and Q4 together cover all four FY26 quarters, H1, and Q2 and Q4 of FY25.
- **Trend:** three annual reports with comparatives span four years.
- **Narrative:** management discussion, the calls and the presentations.
- **Comparative:** every company has the same periods, so a comparison never fails for lack of a document.
- **Unanswerable:** FY24 quarters and FY27 are deliberately absent.
- The Q4 FY25 call gives guidance for FY26, which the FY26 documents then check. The v1.5 guidance tracker needs this.
- Q2 is used rather than Q4 FY25 results, because the FY25 annual report already has the audited FY25 figures, and Q2 adds the H1 period.

### Which file counts as the document

- **Annual report:** the single full PDF, never the separate section files, so page numbers match the report.
- **Quarterly results:** the file with both standalone and consolidated results where the company publishes one, otherwise the consolidated results. The `notes` column records which.
- **Presentation:** if a company publishes no slide deck for the quarter, its results fact sheet is used instead, and `notes` says so (TCS, Infosys).

## Collection

- **Every file is downloaded by hand.** There is no downloader, because:
  - NSE's terms of use forbid automated data collection.
  - BSE's website refuses scripted requests.
  - Infosys's and TCS's websites block scripts.
  - ICICI Bank's robots.txt disallows PDFs.
  - Downloading by hand avoids those questions for about 160 files.
- **Company investor pages come first.** NSE or BSE copies are used only when the company's own copy can't be found.
- **A URL is recorded only if someone has actually seen it,** in a search result or a browser. It is never built from a pattern. Until then the row says `missing`, and `notes` names the page where the file is listed.
- **`status`** is `pending` until the file is in `data/raw/`. Then `uv run python -m ingest.manifest --update` records its SHA-256 and sets it to `downloaded`. The check fails on:
  - a file whose name is not in the manifest,
  - a file that is not a PDF, such as a saved error page,
  - a file that changed after it was recorded,
  - the same file saved under two names,
  - a download with no source URL.
- **File names follow one pattern,** for example `TCS_FY2026_Q4_concall_transcript.pdf`, from the code in `ingest/manifest.py`.
- **The PDFs are not committed.** The repo holds only URLs and hashes, and answers quote short excerpts with a citation.

## Pilot first

Reliance, TCS, Infosys and HDFC Bank (32 files) are collected first. Ingestion (M3) and fact extraction (M4) are built and checked on them. All 160 must be ingested before the evaluation runs (M9), because the golden set covers every company.

## Ground truth

Figures from news articles or data sites are never used as ground truth. Searches for this ADR found sites disagreeing on the same quarter's profit, often by mixing standalone and consolidated figures. A golden-set answer counts only when it is checked against the cited page of the filing itself.

## Risks

| Risk | Plan |
|---|---|
| Scanned pages with no text | Prefer the company's typeset PDF. M3 reports pages without text |
| Restated figures (ITC demerger; per-share figures after bonus issues) | `superseded_by`; used for golden-set questions on purpose |
| Mergers and consolidation changes (HDFC Bank in FY24) | Answers must say when years are not like-for-like |
| Reports in Hindi and English | Use the English version; the embedding model is English only |
| Double-page spreads (Reliance) | The page number is the PDF page |
| A company with no call or transcript in a quarter | Record it in `notes`; that quarter's presentation covers narrative questions |
| Banks moving their websites to `.bank.in` | The hash, not the URL, identifies a file. Record the URL actually used |
| Corrected or revised filings (HDFC Bank revised its FY25 report) | Keep the latest version and note it |

## What would change our mind

- Too many transcripts are missing: use the Q4 presentation for narrative questions and change the mix.
- A company's filings turn out to be mostly scanned: swap it for another company in the same sector.
- An exchange publishes an official bulk-download service with clear terms: reconsider automating collection.

## Sources

- [NSE Nifty 50 constituent list](https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv)
- [NSE Terms of Use](https://www.nseindia.com/nse-terms-of-use)
- [NSE guidance note on analyst and investor meets](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Guidance%20note%20on%20disclosures%20pertaining%20to%20analysts%2C%20institutional%20investors%20meet%20and%20best%20practices.pdf)
- robots.txt files of the company websites, read on 2026-12-22
