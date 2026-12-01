# Fiscal labels of the six GraphRAG priority companies, November 30, 2026

Scope: original 10-K and 10-Q filings of GOOGL, AMZN, WMT, INTC, CAH and WDC
(`config/graphrag_priority.json`), filed from January 1, 2021, through the SEC's
listing of November 30, 2026. Rules: `fiscal-labels-v1` ([guide](../fiscal-labels.md)).
One row per filing: [CSV](fiscal-labels-graphrag-2021-2026.csv).

## Method

1. The SEC submissions API listed 144 filings, 24 per company. Each filing's
   extracted XBRL instance (`*_htm.xml`) was downloaded from its EDGAR folder. Its URL
   and SHA-256 are in the CSV.
2. `extract_facts()` (facts-v1) extracted 171,985 facts with no failures. They were
   stored in a local PostgreSQL 16 database migrated through 018, with one passed
   legacy processing set per filing. This was a reconstruction from the SEC, not the
   shared database.
3. `finance.filing_fiscal` and `python -m sec_pipeline.fiscal_labels --env-file ...`
   were run on that database and compared.
4. The resulting `stored-dei-assertions.json` was passed as `--dei` to
   `scripts/validate_fiscal_labels.py` from the
   [GraphRAG fiscal QA](https://github.com/michaelliruoxi/data_engineering_kpmg/pull/62)
   at commit `8cee738`. That script derives labels from EDGAR calendar rules alone.

## Results

**144 of 144 filings passed.** No issue was raised.

| Ticker | Filings | Passed | First label | Last label | Gaps in labels |
| --- | ---: | ---: | --- | --- | --- |
| GOOGL | 24 | 24 | FY2020 | FY2026Q3 | none |
| AMZN | 24 | 24 | FY2020 | FY2026Q3 | none |
| WMT | 24 | 24 | FY2021 | FY2027Q3 | none |
| INTC | 24 | 24 | FY2020 | FY2026Q3 | none |
| CAH | 24 | 24 | FY2021Q2 | FY2027Q1 | none |
| WDC | 24 | 24 | FY2021Q2 | FY2027Q1 | none |

- Every filing has exactly one undimensioned `DocumentFiscalYearFocus` and
  `DocumentFiscalPeriodFocus`. No DEI fact in the 144 filings is dimensioned or nil.
- DEI `DocumentType` equals the form and `DocumentPeriodEndDate` equals the SEC
  report date in all 144. The period fact's context ends on that date.
- Every 10-Q's context is its year to date: 89–98 days for Q1 (Intel's FY2022 and
  Western Digital's FY2026 first quarters had 14 weeks), 181–189 for Q2 and 273–280
  for Q3. Every year is 364–371 days long.
- DEI namespaces in use: `dei/2020-01-31` (62 facts), `dei/2021` (83), `dei/2021q4` (36),
  `dei/2022` (123), `dei/2023` (121), `dei/2024` (122), `dei/2025` (120) and `dei/2026` (65).
- `finance.filing_fiscal` and the Python reader agree on every filing's status, issues,
  label and DEI values: 0 differences.

## Independent calendar comparison

The GraphRAG fiscal QA accepted all 144 exported records as qualified DEI evidence
(`stored_context_qualified`). Its calendar labels matched DEI for **132 filings, with no
mismatch**. It gave no label for 12 filings whose fiscal years its calendar file
(`config/graphrag_fiscal_calendars.json`, `first_fy` and `last_fy`) does not cover:

| Ticker | Filings outside the calendar's years |
| --- | --- |
| GOOGL, AMZN, INTC | FY2020 10-K |
| WMT | FY2021 10-K |
| CAH | FY2021 Q2, Q3 and 10-K; FY2027 Q1 |
| WDC | FY2021 Q2, Q3 and 10-K; FY2027 Q1 |

Covering these years would require extending `first_fy` to 2020 for GOOGL, AMZN and
INTC, and to 2021 for WMT, CAH and WDC, and `last_fy` to 2027 for CAH and WDC.

## Not covered here

- The shared database. The GraphRAG fiscal QA counted 120 of these filings there on
  November 23. Running `python -m sec_pipeline.fiscal_labels --config
  config/graphrag_priority.json --env-file .env` against it gives the served labels and
  the remaining gaps.
- Original HTML. Only the XBRL instances were read.
