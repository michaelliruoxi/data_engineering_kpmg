# Fiscal year and fiscal period labels

Every 10-K and 10-Q says on its XBRL cover which fiscal year and period it reports:
`dei:DocumentFiscalYearFocus` (`2027`) and `dei:DocumentFiscalPeriodFocus` (`FY`, `Q1`,
`Q2` or `Q3`). The pipeline already stores both in `sec.financial_facts`. Fiscal labels
read them back, check them, and give every filing one label in one set of database
fields:

| Field | Example | Meaning |
| --- | --- | --- |
| `fiscal_year` | `2027` | The filer's own fiscal year. |
| `fiscal_period` | `Q1` | `FY` for a 10-K; `Q1`, `Q2` or `Q3` for a 10-Q. |
| `fiscal_label` | `FY2027Q1` | `FY2027` for a 10-K, `FY2027Q1` for a quarter. |
| `fiscal_status` | `passed` | `passed`, `review_required`, or `missing`. |
| `fiscal_issues` | `{}` | The mismatch checks that failed. See [Checks](#checks). |

The three label fields are filled only when `fiscal_status = 'passed'`. Otherwise
they are `NULL`, and `fiscal_issues` gives the reason, as `finance.metric_value`
does for metrics.

The fiscal year is the filer's own, not the calendar year:

| Company | Fiscal year ends | Latest filing in scope | Label |
| --- | --- | --- | --- |
| GOOGL, AMZN | December 31 | 10-Q for September 30, 2026 | `FY2026Q3` |
| INTC | Last Saturday in December (FY2022 had 53 weeks) | 10-Q for September 26, 2026 | `FY2026Q3` |
| WMT | January 31 | 10-Q for October 31, 2026 | `FY2027Q3` |
| CAH | June 30 | 10-Q for September 30, 2026 | `FY2027Q1` |
| WDC | Friday nearest June 30 (FY2026 had 53 weeks) | 10-Q for October 2, 2026 | `FY2027Q1` |

A label describes the filing. It does not change any fact's period or a
comparative column's dates. A 10-Q labelled `FY2027Q1` still contains facts for the
prior year's quarter.

## Who does what

| Owner | Part | Where |
| --- | --- | --- |
| Facts owner | Read the DEI facts from `sec.financial_facts`, export them with their locators | `python -m sec_pipeline.fiscal_labels`, `sec.dei_fiscal_facts` |
| Integration (Michael) | One set of fiscal fields for every filing; mismatch checks | `finance.filing_fiscal` (migrations 018 and 019) |
| Validation | Compare the labels with independent calendars and released outputs | `scripts/validate_fiscal_labels.py` in the [GraphRAG fiscal QA](https://github.com/michaelliruoxi/data_engineering_kpmg/pull/62), which reads `stored-dei-assertions.json` as its `--dei` input |

## Read the labels

`finance.filing_fiscal` has one row per filing, for the version `finance.filing`
serves. Select companies by CIK, because tickers are display fields (Alphabet's can
read `GOOG` or be empty):

```sql
SELECT ticker, form, filing_date, reporting_period_end, fiscal_label, fiscal_status, fiscal_issues
FROM finance.filing_fiscal
WHERE cik IN ('0001652044', '0001018724', '0000104169', '0000050863', '0000721371', '0000106040')
ORDER BY cik, reporting_period_end;
```

Tables, cells, chunks and metrics take the label of their filing through `filing_id`:

```sql
SELECT ff.fiscal_label, s.statement_type, s.table_key
FROM finance.statement s
JOIN finance.filing_fiscal ff USING (filing_id)
WHERE ff.ticker = 'WMT' AND ff.fiscal_status = 'passed';
```

The review queue is everything that did not pass:

```sql
SELECT ticker, accession_number, form, reporting_period_end, dei_fiscal_year, dei_fiscal_period, fiscal_issues
FROM finance.filing_fiscal
WHERE fiscal_status <> 'passed'
ORDER BY ticker, reporting_period_end;
```

`dei_fiscal_year`, `dei_fiscal_period`, `dei_document_type`, `dei_period_end` and
`dei_current_fiscal_year_end` show what the filing itself states, even when the label
is withheld. `dei_fact_ids` lists the facts read. `sec.dei_fiscal_facts` shows each
of them with its context, XPath and entity, in every stored fact version:

```sql
SELECT extraction_version, concept_name, raw_value, qualified, period_start, context_end, context_ref, xpath
FROM sec.dei_fiscal_facts
WHERE filing_id = '...'
ORDER BY extraction_version, concept_name;
```

Filter `sec.dei_fiscal_facts` by `filing_id`. Both views only read, and the reader
role can select them. A filter on `ticker`, `cik` or `company_id` is applied before
any facts are read. Without one, the view reads every filing's DEI facts: see the
optional index under [Deploying migrations 018 and 019](#deploying-migrations-018-and-019).

## Checks

A fact counts only when it is in a DEI namespace (every release form, including
`dei/2021q4` and `dei/2020-01-31`), undimensioned, not nil, and has a value. Facts
under `dei:LegalEntityAxis` and other dimensions remain in the evidence but do not count.

| Issue | Meaning | Status |
| --- | --- | --- |
| `no_fact_scope` | The filing has no processed fact version to read. | missing |
| `no_dei_facts` | The fact version holds none of the five DEI cover facts. | missing |
| `fiscal_year_missing` / `fiscal_period_missing` | The fact is absent. | missing |
| `fiscal_year_conflict` / `fiscal_period_conflict` | The fact has more than one value. | review |
| `fiscal_year_invalid` / `fiscal_period_invalid` | Not a four-digit year, or not a DEI period code. | review |
| `document_type_missing` / `_conflict` / `_mismatch` | `dei:DocumentType` is absent, repeated with different values, or not the filing's form (an amendment may give its original form). | review |
| `period_end_missing` / `_conflict` / `_invalid` | `dei:DocumentPeriodEndDate` is absent, repeated with different values, or not a YYYY-MM-DD date. | review |
| `report_date_missing` | `sec.filings` has no SEC report date for the filing, so nothing outside the filing confirms its period end. | review |
| `period_end_mismatch` | `dei:DocumentPeriodEndDate` differs from the SEC report date in `sec.filings`. | review |
| `unsupported_form` | Not a 10-K, 10-Q or amendment of one, such as a transition 10-KT. | review |
| `form_period_mismatch` | A 10-K not tagged `FY`, or a 10-Q not tagged `Q1`, `Q2` or `Q3`. | review |
| `context_end_mismatch` | The period fact's own context does not end on `dei:DocumentPeriodEndDate`. | review |
| `context_length_mismatch` | That context is not a quarter (80–100 days), the year to date (170–200, 260–290) or a year (350–380). | review |
| `fiscal_year_implausible` | No fiscal year of that name can end near the report date. | review |
| `entity_mismatch` | The DEI facts name another CIK than the filing's. | review |
| `duplicate_fiscal_label` | Another original filing of the company has the same label. | review |
| `fiscal_sequence_out_of_order` | Labels do not advance with report dates (Q1 < Q2 < Q3 < FY < next Q1) at this filing. | review |

`fiscal_year_implausible` estimates the year end three months per remaining quarter
after the report date, less 15 days, so that a 52/53-week year closing in early
January keeps the prior year's name. A year may be named for the calendar year in
which it ends. A year that ends from January to March may also be named for the
year in which it began, as some retailers do.

The two company checks catch a quarter tagged with the wrong year that is plausible
on its own. Walmart's quarter ended April 30, 2026, is `FY2027Q1`. Tagged `FY2026`, it
would pass the per-filing checks, because a year ending in January may be named for
the year in which it began. It would duplicate the real `FY2026Q1` and follow
`FY2026`, so both company checks would withhold it. Amendments (`amendment_of_id`
set, or a form ending `/A`) receive their own labels but stay out of the company checks.

The company checks cannot tell which of two filings with one label is wrong, so they
withhold both. A filing whose own facts already contradict its year or period is
different: it fails `form_period_mismatch`, `context_end_mismatch`,
`context_length_mismatch` or `fiscal_year_implausible`, and its label is withheld for
that reason. Such a filing claims no label in the company checks, so the correctly
tagged filings beside it keep theirs. A 10-Q that still carries last year's tags, for
example, no longer withholds last year's real quarter and annual report. A filing held
for any other reason, such as a wrong document type, still takes part.

## Facts owner: export the DEI facts

The command reads the database selected by `--env-file` in a read-only,
repeatable-read transaction. A `sec_reader` login is enough. It reads
`sec.financial_facts` directly, so it also works on a database before migration 018.

```bash
uv run --locked python -m sec_pipeline.fiscal_labels --config config/graphrag_priority.json \
  --env-file .env --output outputs/fiscal-labels-20261130
```

- `config/graphrag_priority.json` is the six GraphRAG priority companies, in the
  `config/shortlist.json` format, so the acquisition scripts accept it too. Add
  `--ticker WMT` to select one company.
- `fiscal-labels.csv` has one row per filing. `fiscal-labels.md` is the team summary.
  `fiscal-labels.json` has everything, including each filing's DEI facts with
  locators and the label of every stored fact version.
- `stored-dei-assertions.json` has one record per filing and fact version: the
  accession, `filing_id`, whether `finance.filing` serves that version, the source
  document's ID, URL and SHA-256, and the raw stored DEI facts. Pass it as `--dei`
  to `scripts/validate_fiscal_labels.py`.
- The served label is the one `finance.filing_fiscal` shows. Every other stored fact
  version is labelled too. `fact_versions_disagreeing` marks a filing whose versions
  give different labels. On a database before migration 010, a filing with several
  versions is labelled only when they agree (`fact_scope_conflict` otherwise).
- The company comparison covers every stored filing of the company, as
  `finance.filing_fiscal` does. Only filings dated in the config's window are reported.
- **Gaps in labels** in the summary lists each company's quarters and years between
  its first and last label that no filing claims. A gap is an acquisition or loading
  gap, or a mislabelled neighbour.
- Exit status: 0 when every filing passed and no company has a gap, 2 when the
  report needs attention, 1 for a setup error. The output directory must be new or empty.

Verified archives can be labelled before they are loaded, from a fresh facts-v1
extraction:

```bash
uv run --locked python -m sec_pipeline.fiscal_labels --config config/graphrag_priority.json \
  --archive-root outputs/graphrag-20261130 --output outputs/fiscal-labels-archive-20261130
```

## Six-company validation, November 30, 2026

The SEC lists **144 original 10-K and 10-Q filings** for the six companies filed from
January 1, 2021, through November 30, 2026, 24 per company. Their XBRL instances were
extracted with facts-v1 and loaded into a local PostgreSQL database with legacy
processing sets, and both readers were run on it. This was a reconstruction from the
SEC, not the shared database. [Summary](validation/fiscal-labels-graphrag-2021-2026.md) ·
[CSV](validation/fiscal-labels-graphrag-2021-2026.csv)

| Check | Result |
| --- | --- |
| Labels | **144 of 144 passed**: each filing has one undimensioned year and period that fit its form, its report date, and its context length (89–98 days for a first quarter, 364–371 for a year) |
| Company sequences | No duplicate, out-of-order or missing label: GOOGL, AMZN and INTC run from `FY2020` to `FY2026Q3`; WMT from `FY2021` to `FY2027Q3`; CAH and WDC from `FY2021Q2` to `FY2027Q1` |
| SQL and Python | `finance.filing_fiscal` and `python -m sec_pipeline.fiscal_labels` agree on every status, issue and label (0 differences) |
| Independent calendars | The GraphRAG fiscal QA script read the export as 144 qualified DEI records. Its EDGAR calendar labels match DEI for 132 filings, with 0 mismatches. The other 12 fall outside the fiscal years its calendar covers: FY2020 for GOOGL, AMZN and INTC; FY2021 for WMT, CAH and WDC; FY2027 for CAH and WDC |

The GraphRAG fiscal QA recorded 120 of these filings in the shared database on
November 23. Running the command above against the shared database shows which
filings are missing there. They appear in **Gaps in labels** when they fall between a
company's first and last labelled filings.

This validation ran under `fiscal-labels-v1`. The two changes of version 2 apply to
none of the 144 filings: each has an SEC report date and passes its own checks. The 120
of them held in the project's archive were labelled again under version 2 on December 1,
with the same result.

## Wider sample, December 1, 2026

To see the rules on other filers, the archive reader was run under `fiscal-labels-v2`
on every fourth company in the project's archive, by CIK: 127 companies and 2,471
original 10-K and 10-Q filings.

| Result | Filings |
| --- | ---: |
| Labelled | 2,362 |
| Held: the cover facts name another CIK (`entity_mismatch`), in five companies whose combined filings are stored under a subsidiary | 79 |
| Held: the filing's own facts contradict its year or period | 18 |
| Held: a label repeats or runs backwards between filings that are each plausible alone, in three companies | 12 |
| No DEI facts | 0 |

Of the 2,346 filings that version 1 labelled, 2,342 also agree with the filer's own
`dei:CurrentFiscalYearEndDate`; in three that fact is itself mistagged, and one has
none. Version 1 held 16 more filings than version 2, each one beside a filing that its
own facts contradict. No label changed between the versions.

## Deploying migrations 018 and 019

Migration 018 only creates `sec.dei_fiscal_facts` and `finance.filing_fiscal` and grants
`sec_reader` SELECT on them. Migration 019 replaces `finance.filing_fiscal` with the
`fiscal-labels-v2` rules: the same columns, `report_date_missing`, and the company
checks that leave out a filing its own facts contradict. Neither changes a table, a row
or any other view. Apply them together with `sec-db migrate` as for the earlier
migrations, then check the reader grant, as in [AWS deployment](aws-deployment.md).
`pg_input_is_valid` requires PostgreSQL 16 or later. The shared database runs 17.11.

Optional, for reads of the whole database: a partial index on the five DEI concepts
lets each filing's lookup skip its other facts. Build it outside the migration with
`CONCURRENTLY`, so that fact imports are not blocked while it reads the table:

```sql
CREATE INDEX CONCURRENTLY IF NOT EXISTS financial_facts_dei_fiscal_idx
    ON sec.financial_facts (source_document_id, extraction_version)
    WHERE concept_name IN ('DocumentFiscalYearFocus', 'DocumentFiscalPeriodFocus',
                           'DocumentPeriodEndDate', 'DocumentType', 'CurrentFiscalYearEndDate');
```

On the 144-filing local database (171,985 facts), the index holds 32 kB, and reading
every row of `finance.filing_fiscal` went from 0.38 to 0.011 seconds. One company
took 0.05 seconds without it. The views use the index when it exists and work
without it.

## Limits

- A label is only as good as the filer's tagging. The checks catch tags that
  contradict the filing or its neighbours. A filer that consistently names its years
  in an unusual way would still pass. The independent calendar comparison in the
  GraphRAG fiscal QA covers that case.
- Transition-period filings (10-KT, 10-QT) and periods such as `H1` or `M9` are not labelled.
- A combined filing stored under a subsidiary's CIK is held with `entity_mismatch`,
  because its cover facts name the parent. Every filing of such a company stays
  without a label until the filing is listed under the parent.
- The label rules are `fiscal-labels-v2`. `finance.filing_fiscal` and
  `sec_pipeline.fiscal_labels` implement them separately. `tests/test_fiscal_labels_postgres.py`
  checks that the two agree on every issue. Version 1, in migration 018 alone, did not
  have `report_date_missing` and compared every original filing in the company checks.
