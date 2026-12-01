# Shared S&P 500 SEC Filing Database

This project provides a shared PostgreSQL database of S&P 500 companies' annual
and quarterly SEC reports. The automated pipeline downloads original filings
from EDGAR, extracts financial facts and statements, organizes report text into
sections and passages, and loads the results into AWS RDS. Approved teammates
can browse the same data in DBeaver or query it directly from Python.

## Current status

Last checked against the shared database on November 30, 2026, at 3:08 p.m.
Eastern. Loading has been paused since November 21, and every figure below is
the same as in that day's check: the newest processing set in the database was
stored on November 21 at 6:23 p.m.

| Area | Where it stands |
| --- | --- |
| Five-year S&P 500 backfill | Every in-scope filing has been attempted. Of the 9,833 filings, `finance.filing` serves 9,706 (98.7%): 9,065 with their statements and 641 with facts and report text only. The other 127 are not in the database. |
| Coverage by filing year | Between 98.4% and 99.2% of each year's filings are served, and 90% to 94% have their statements. See [coverage by filing year](#coverage-by-filing-year). |
| Filings without statements | 641 filings are served as `filing-import-v3-text`: facts, report text, sections, and chunks, but no statement tables, because the tables could not be extracted reliably. The reason is stored with each filing. |
| Filings not loaded | 127 filings from 37 companies failed a source check and store nothing. Citigroup is the only company with no filing served. See [filings not loaded](#filings-not-loaded). |
| [Ten-company shortlist](#ten-company-shortlist) | All 233 filings from 2021–2026 have been served under the newest processing profile, `flagged-layout-v8`, since November 12, 2026. |
| What readers are served | Of the 9,706 served filings, 8,640 are on `filing-import-v3`, 419 on `automated-v8`, 6 on `filing-import-v4`, and 641 on `filing-import-v3-text`. The `automated-v8` filings are 200 shortlist filings and 219 filings from 75 other companies that pass only under that profile. The database also holds the 33 shortlist filings dated before the backfill window. |
| Shared database | Migrations 001–017 are applied (ledger read on November 17), and the repository holds no later migration. The database was 45.2 GiB on a 70 GiB volume. |
| Known gaps | Reports filed jointly by a parent and its subsidiaries are listed under a subsidiary, and one Qualcomm report is served with wrongly flagged amounts. See [known gaps](#known-gaps). |
| Work not finished | 65 filings that a parser change merged on November 21 can now read with their statements have not been re-imported yet. The 641 filings without statements and the 127 not loaded need further parser work. |

Do not read these figures as a finished backfill. They say what is served, what
is served without statements, and what is missing. For live counts, query
`finance.filing` or use the [run-status commands](docs/automated-backfill.md#receiving-database-reconciliation-read-only).

### Coverage by filing year

| Filing year | In scope | With statements | Text only | Not loaded |
| --- | ---: | ---: | ---: | ---: |
| 2021, from October 13 | 475 | 428 | 43 | 4 |
| 2022 | 1,942 | 1,748 | 166 | 28 |
| 2023 | 1,953 | 1,785 | 141 | 27 |
| 2024 | 1,971 | 1,842 | 108 | 21 |
| 2025 | 1,994 | 1,852 | 111 | 31 |
| 2026, to October 13 | 1,498 | 1,410 | 72 | 16 |
| **Total** | **9,833** | **9,065** | **641** | **127** |

By form, 2,177 of the 2,456 annual reports and 6,888 of the 7,377 quarterly
reports have their statements. The split by year and form comes from the same
database check.

### Filings not loaded

The 127 missing filings failed a check that the loader does not relax, so
nothing of them is stored, not even their text.

| Filings | Cause | Mostly |
| ---: | --- | --- |
| 62 | A printed number is tagged only in part, so the page and the XBRL value cannot be compared | PNC (15), Regions (14), Church & Dwight (6), Dominion Energy (6) |
| 48 | The XBRL facts cannot be matched one for one to the inline tags, usually because the statements are in an exhibit | Citigroup (20), IBM (5), Progressive (5), BNY Mellon (5) |
| 10 | The registrant of a combined filing cannot be identified unambiguously | Public Service Enterprise Group (5), Host Hotels (5) |
| 7 | Single cases, such as malformed XML or a period that contradicts the filing | Public Service Enterprise Group (2), Allegion, GE HealthCare, PPL, PulteGroup, Wells Fargo |

## Dataset scope

| Item | Coverage |
| --- | --- |
| Company universe | The S&P 500 membership snapshot dated October 13, 2026: 500 issuers and 503 share-class tickers |
| Filing window | October 13, 2021 through October 13, 2026, inclusive, based on filing date |
| Report types | Original **10-K** annual reports and **10-Q** quarterly reports; amendments are excluded |
| Financial data | XBRL facts with units, periods, dimensions, and original values; primary income, balance-sheet, and cash-flow statements |
| Report content | Cleaned report text, detected sections, and smaller text chunks with source references |
| Issuer history | Explicitly verified predecessor relationships, retaining the original filing company and CIK |
| Sources | Original documents and filing metadata from SEC EDGAR; index membership from a dated Wikipedia snapshot; current ticker mappings from the SEC |

The universe follows companies in the current snapshot, rather than every
company that belonged to the index at any point during the five-year period.
A new issuer may have fewer than five years of reports. Predecessor filings are
included only through a verified relationship; mergers and accounting-basis
changes still matter when comparing results. See the
[scope and predecessor-history guide](docs/automated-backfill.md).

## How the pipeline works

1. **Discover:** identify companies by SEC CIK and find their in-scope filings.
2. **Download:** archive the SEC source files and record their URLs, hashes, and retrieval dates.
3. **Extract and validate:** parse facts, statement cells, text, sections, and chunks; check source identity and correspondence.
4. **Load:** commit each accepted filing in one database transaction and save queue progress for resumption.

The importer runs as ordinary Python code; routine downloading, extraction,
validation, and loading do not require AI calls. Failed filings remain recorded
for investigation. Runs reuse unchanged imports for the selected version and
database. Scheduled refreshes require a separately configured scheduler; a
single batch invocation is not a recurring job.

A filing whose statement tables cannot be extracted reliably is still loaded
with its facts, report text, sections, and chunks, as `filing-import-v3-text`,
and the reason is stored with it. After a parser repair, such filings are read
again from the archived sources. One that passes is stored as a separate
`filing-import-v3` set with its statements.

Source documents remain in the ingest machine's archive. The database stores
their provenance and extracted content; connecting to RDS does not download the
original HTML/XML files to your computer.

A parser change never overwrites stored output. Each
[processing profile](#processing-profiles) writes its reports, sections, chunks,
and tables under its own version, beside the earlier ones. Stored facts are
reused only when the whole payload agrees. From `corrected-layout-v5` onward, a
newly loaded version stays unpublished until someone selects it, and a
publication can be rolled back.

## Ten-company shortlist

The team's shortlist is **AAPL, CASY, MCK, MDT, MSFT, MU, NKE, NTAP, PH, and
TTWO**: original 10-K and 10-Q reports filed from January 1, 2021. The
October 29, 2026 snapshot holds 233 filings, 59 annual and 174 quarterly. Every
one of them has passed validation and is served.

| Check | Result | Details |
| --- | --- | --- |
| Report sections and chunks | All 233 filings passed. 3,704 sections and 44,057 chunks were checked against the original Part/Item headings, with no missing expected heading, source-location error, or chunk gap. | [Section audit](docs/report-section-validation.md) |
| Financial facts | 290,632 XBRL facts were extracted and none was dropped. All 259,598 numeric values equal the inline HTML. One NetApp filing was held for review and later traced to a company tagging error. | [Fact coverage](docs/validation/fact-coverage-2021-2026.md) |
| Statements and source acceptance | `flagged-layout-v8` accepts all 233, and the shared database stores all 233 as passed sets. `reviewed-layout-v6` and `audited-layout-v7` accept 227, of which 225 can be published. | [Profile upgrade guide](docs/reviewed-layout-upgrade.md#flagged-profile-v8) |
| Filings outside the shortlist | The same rules were run on 97 filings from 38 other issuers. The reviewed profile accepts 59. The rest are rejected, not loaded with guesses. | [Outside audit](docs/reviewed-layout-upgrade.md#layouts-accepted-after-the-november-11-audit) |

**Company tagging errors.** Eight of the 233 filings contain XBRL tags that
contradict the company's own printed page. Examples are a prior-year column
tagged with the current quarter, and a tag that covers `16` of a printed `16.7`.
Earlier profiles rejected six of these filings and held two for review.
`flagged-layout-v8` loads all eight and records each bad tag as a defect: 35 in
total, 33 statement cells and 2 at fact level. A flagged cell keeps its printed
text and is linked to no fact. `sec.analysis_ready_facts`,
`sec.analysis_ready_statement_cells`, and `finance.metric_evidence` leave the
flagged facts out. Nothing is repaired or guessed: `sec.source_tagging_defects`
stores what the page prints beside what the tag claims. The
[NetApp source review](docs/ntap-source-review.md) walks through two cases.

**Tables after the cash flow statement.** `flagged-layout-v8` also extracts the
closing-cash reconciliation and the supplemental cash flow disclosures printed
directly after a cash flow statement, as further segments of that statement.
On the shortlist these are the supplemental disclosures in 17 Casey's filings
and the cash reconciliation in two of them.

**Loaded and published on November 12, 2026.** Migrations 011–017 are applied
to the shared database. All 233 filings were loaded as passed `automated-v8`
sets and then published, and no publication has been rolled back. The `finance`
views and the analysis-ready views now serve these sets. The shared database
holds the same 35 recorded tagging errors in the same eight filings. The earlier
versions of these filings remain stored beside the new ones and can still be
selected explicitly.

One follow-up remains for anyone who keeps a retrieval index. The report,
section, and chunk IDs of these filings changed, so rebuild any index built
before November 12.

The [rollout sequence](docs/reviewed-layout-upgrade.md#rollout-sequence)
describes the load procedure and how to withdraw a publication. Acquisition of
the source archives, including Exhibit 21 documents for annual reports, is
covered in the [shortlist acquisition guide](docs/shortlist-acquisition.md).

## Database structure and financial reads

Start in **Schemas → finance → Views** in DBeaver after migration 010 is
installed. This browsing schema groups the existing source data into familiar
financial views. The `sec` schema retains the original facts, tables, report
text, citations, and processing history.

[![Financial database entity-relationship diagram](docs/database-finance.png)](docs/database-finance.svg)

[Open the full-size SVG](docs/database-finance.svg) · [View definitions and example queries](docs/database-finance.md)

The diagram shows logical relationships between SQL views. `ID` and `REF`
identify row keys and join fields; they do not add database constraints to views.

| Start here | What it contains |
| --- | --- |
| `finance.company` | Company name, CIK, and current display ticker |
| `finance.filing` | Filed reports and the exact processing version selected for browsing |
| `finance.income_statement` | Revenue, cost of revenue, operating income, net income, and diluted EPS |
| `finance.balance_sheet` | Cash, assets, liabilities, equity, and debt components |
| `finance.cash_flow_statement` | Operating cash flow, cash PP&E purchases, calculated free cash flow, and dividends |
| `finance.filing_section` / `finance.filing_chunk` | Report sections and source-linked retrieval passages |
| `finance.metric_value` / `finance.metric_evidence` | Metric status, formulas, original fact IDs, and source evidence |

Each statement row belongs to **one filing, processing version, exact period,
and currency**. A quarter and a nine-month total remain separate. Repeated
historical periods in different filings remain separate as-filed observations.
Amounts use original currency base units; EPS is currency per share. No currency
conversion or implicit restatement selection is performed.

Read `metric_status` with the values. Missing or conflicting values are `NULL`,
not zero, and review-required versions withhold numeric metrics. Free cash flow
requires matching operating cash flow and cash PP&E purchases. Debt excluding
leases requires all three documented borrowing components.

```sql
SELECT accession_number, period_start, period_end, currency,
       revenue, net_income, eps_diluted, metric_status
FROM finance.income_statement
WHERE ticker = 'MSFT'
ORDER BY filing_date DESC, period_end DESC, period_start DESC;
```

The browsing version is a published `tables-v5` or later set when one exists,
otherwise an explicit legacy preference, otherwise the newest `tables-v4`
source-family version, otherwise the newest passed legacy version with facts.
`selection_reason`, status, coverage, and IDs expose that choice; no original
processing preference is changed. Current views can change after new imports.

See the [financial browsing guide](docs/database-finance.md) for definitions,
selection rules, provenance queries, and limitations. For source-level analysis,
use the [original schema and report-section guide](docs/database-browsing.md)
and [source browsing queries](docs/database-browsing-queries.sql). Legacy
preferred catalogs remain available and still require an explicit selection;
the `finance` views can be used when those catalogs are empty.

### What each served set means

`finance.filing` shows the set a filing is served from in `set_key`, and why in
`selection_reason`. Record the set key with any saved analysis.

| `set_key` | Filings | What you get |
| --- | ---: | --- |
| `filing-import-v3` | 8,640 | Facts, the three primary statements, report text, sections, and chunks |
| `automated-v8` | 419 in scope, 452 in all | The same content under `flagged-layout-v8`, for the shortlist and for filings that contain a company tagging error. `selection_reason` is `explicit_corrected_preference`. |
| `filing-import-v4` | 6 | The same content from the October 13 `tables-v4` load |
| `filing-import-v3-text` | 641 | Facts, report text, sections, and chunks, but no statements. `filing_overview.configuration->'tables_unavailable'` gives the reason. |

Three things changed for readers during November 2026:

- **A filing's served set can change.** A filing first stored as
  `filing-import-v3-text` gains a second set, `filing-import-v3`, when a later
  reading of its archived source passes. `finance.filing` serves the newest
  passed set, so it moves to the new one unless an explicit preference pins the
  older set. Earlier sets stay stored and can be selected explicitly.
- **Filings published under `automated-v8` have new report, section, and chunk
  IDs.** That is the 233 shortlist filings, published on November 12, and 219
  filings from 75 other companies, published between November 18 and 20.
  Rebuild any retrieval index that was built on their earlier IDs. The earlier
  versions remain in `sec.chunk_citations_history`.
- **Company tagging errors are flagged, not repaired.** In an `automated-v8`
  set, a statement cell whose XBRL tag contradicts the printed page has
  `resolution_status` `source_defect`: printed text but no linked fact.
  `sec.source_tagging_defects` gives the reason, and the flagged facts are left
  out of `sec.analysis_ready_facts`, `sec.analysis_ready_statement_cells`, and
  `finance.metric_evidence`.

`sec.analysis_ready_facts` and `sec.analysis_ready_statement_cells` return only
the served set. To read an older version, select its `processing_set_id` in
`sec.source_fact_catalog` or `sec.source_statement_cells`.
`finance.processing_revision` shows the profile and parser revisions each set
recorded. The reader role, `sec_reader`, can select from every view and table
named here. See
[reader behavior after the upgrade](docs/reviewed-layout-upgrade.md#reader-behavior-and-pre-migration-inventory)
for the full selection rules, and the
[layout rules](docs/automated-backfill.md#layouts-accepted-on-corroboration) for
the statement layouts `filing-import-v3` reads.

### Company tickers and data interpretation

`companies.cik` is the stable SEC issuer identifier. `companies.ticker` is a
current display symbol matched to that same CIK using SEC ticker data. For an
index member with multiple share classes, one SEC-confirmed index symbol is
selected for display; the local reference retains all listed symbols. Some
subsidiaries, operating partnerships, and predecessor issuers have no current
SEC ticker mapping and remain NULL. Do not substitute their parent's ticker.
See [ticker updates and selection rules](docs/company-tickers.md).

Keep each financial value's unit, period, dimensions, and source beside it.
Missing values are not zero. Untagged dashes and source discrepancies retain
their evidence and review status. Section names are detected labels unless
their validation status says otherwise. A completed backfill does not make all
figures comparable or every section label independently verified.

### Known gaps

#### Combined filings

Some companies file one report together with their subsidiaries. Duke Energy,
Southern Company, NextEra Energy, Exelon, Dow, and Simon Property Group are
examples. The database stores such a report once, under the company whose SEC
archive folder holds it, and that is often a subsidiary. `finance.filing` then
lists the report under the subsidiary's name and CIK, with no ticker, although
the statements stored are the parent's consolidated statements. Duke Energy's
reports appear under Duke Energy Progress, Southern Company's under Alabama
Power, and NextEra Energy's under Florida Power & Light.

The loader's records show 493 served filings listed under a company other than
the index member. This count was not taken from the database. For 25 index
members, mostly utilities, that is every filing served, so their own CIK and
ticker return nothing. CenterPoint Energy has 19 of its 20 filings listed that
way, Williams 7, and FirstEnergy 6. This is not fixed yet. Until it is, find
these reports by accession number or by the subsidiary's name. For a filing
loaded with its statements, `sec.issuer_filing_history` also links the parent:

```sql
SELECT original_cik, company_name_as_filed, accession_number, form, filing_date
FROM sec.issuer_filing_history
WHERE current_cik = '0001326160'  -- Duke Energy
  AND relationship = 'co_registrant'
ORDER BY filing_date DESC;
```

A parent whose combined filings are all stored as text only has no such rows.

#### One Qualcomm report with wrongly flagged amounts

Qualcomm's annual report for fiscal 2024, accession `0000804328-24-000075`, is
served from an `automated-v8` set that misreads two income statement column
headers. It records 48 correctly tagged fiscal-year amounts as tagging errors,
so those amounts are left out of the analysis-ready views and
`finance.metric_evidence` for that filing. The printed text of the cells is
intact. Withdrawing
the set is a write to the shared database and has not been done. A scan of
every `automated-v8` set stored on November 19 found no second case, later
batches were checked column by column before they were loaded, and a guard
merged that day keeps the reading from being accepted again.

## Choose how to connect

**You can use DBeaver, connect directly from Python, or use both.** Have your database credentials ready, then follow the option that fits your work.

| What you want to do | Which option to use | What you need |
| --- | --- | --- |
| Browse tables, inspect a few records, run SQL manually, or export a CSV | [Option A: DBeaver](#option-a-connect-with-dbeaver) | DBeaver, your database login, and the AWS certificate |
| Pull data into a script or notebook for analysis or a repeatable workflow | [Option B: Direct Python connection](#option-b-connect-directly-from-python) | This repository, its Python environment, your database login, and the AWS certificate |
| Check the data visually, then automate the analysis | [Use both together](#use-dbeaver-and-python-together) | Complete the setup for each option once |

Both options connect from your computer to the **same PostgreSQL database on AWS**. DBeaver displays query results in a desktop app; Python loads them into variables and DataFrames. Python does not connect through DBeaver, and DBeaver does not need to be installed or running for Python to work. Saving a connection in DBeaver does not configure Python automatically.

You do not need an AWS account or a local PostgreSQL server to use the shared database. Both options use the same assigned login and `verify-full` SSL with the AWS certificate. A read-only account has the same permissions in either tool.

## Database credentials

Use the **database username and password already shared with you**. Keep them private. If you cannot find your credentials or your login fails, contact Michael.

## Option A: Connect with DBeaver

Choose this option to work with the database through menus, tables, and a SQL editor. You can complete this section without setting up Python or downloading this repository.

### A1. Install DBeaver and download the certificate

1. Download [DBeaver Community](https://dbeaver.io/download/), choose the version for your computer, and install it.
2. Download the [AWS security certificate](https://truststore.pki.rds.amazonaws.com/us-east-1/us-east-1-bundle.pem). This small file helps DBeaver check that it is connecting to the correct server.
3. Save it somewhere you can find again, such as a folder called **Database Access** in Documents. Keep the filename **`us-east-1-bundle.pem`**. Do not delete or move it after connecting.

If the certificate link opens a page of text instead of downloading a file, save that page with the filename above. It should end in `.pem`, not `.html` or `.txt`.

### A2. Enter the connection details

Open DBeaver and choose **Database → New Database Connection**. Select **PostgreSQL**, then click **Next**. PostgreSQL is simply the type of database we use.

Check whether DBeaver is asking for a **Host** or a **URL**. They use different formats. In Host mode, fill in Host, Port, and Database separately. In URL mode, use the full URL below instead.

| Box in DBeaver | What to enter |
| --- | --- |
| **Host** (Host mode only) | `sec-filings.cghyw6082mug.us-east-1.rds.amazonaws.com` — enter this only in the **Host** box. |
| **Port** | `5432` |
| **Database** | `sec_filings` |
| **URL** (URL mode only) | `jdbc:postgresql://sec-filings.cghyw6082mug.us-east-1.rds.amazonaws.com:5432/sec_filings` |
| **Username** | The database username the administrator gave you |
| **Password** | The matching database password |

Putting only the Host address into the **URL** box causes **Invalid JDBC URL**. The full URL includes the required `jdbc:postgresql://` beginning, port, and database name. Enter these values in DBeaver, not your web browser. The username and password are for this database, not for an AWS account.

### A3. Set up SSL and test the connection

In the same connection window:

1. Open the **SSL** tab. If you cannot see it, click **+** and select **SSL**.
2. If there is a **Use SSL** checkbox, turn it on.
3. Set **SSL Mode** to **`verify-full`**.
4. In **CA Certificate**, choose the `us-east-1-bundle.pem` file you saved in A1.
5. Leave **Client Certificate** and **Client Private Key** empty.
6. Click **Test Connection**. If DBeaver asks to download a PostgreSQL driver, allow it; this is the component it needs to talk to the database.
7. When the test succeeds, click **Finish**.

SSL protects the connection. The `verify-full` setting also checks the server's identity. Keep that setting enabled. If the options on your screen differ, ask the administrator to help with the [SSL settings](https://dbeaver.com/docs/dbeaver/SSL-Configuration/).

**Success at this step:** the connection test succeeds, and your new database connection appears in DBeaver's left-hand panel.

### A4. Open the filing list

You can now browse the data by clicking through the folders:

1. Expand your saved connection in the left-hand panel. It may be named **postgres**, or another name you chose. Open **Databases → sec_filings** if the Databases folder is shown.
2. Open **Schemas → sec → Views**. Think of `sec` as the folder containing this project's information.
3. Double-click **filing_catalog**.
4. Select the **Data** tab to display its rows.

`filing_catalog` is a prepared summary of the reports in the database. You do not need to write a query to view it. See [DBeaver's Data tab help](https://dbeaver.com/docs/dbeaver/Data-Editor/) if needed.

These column names may be unfamiliar:

| Column | What it means |
| --- | --- |
| `company_name` | The company that submitted the report |
| `ticker` | A current SEC-matched display symbol, when one is available |
| `cik` | The company's stable SEC identifier |
| `form` | `10-Q` means a quarterly report; `10-K` means an annual report |
| `filing_date` | The date the report was filed |
| `accession_number` | The report's unique reference number |
| `source_document_count` | How many original source files are recorded for that report |

**What you should see:** the annual and quarterly filings loaded for the
company universe and filing window above. Filter by CIK or ticker, then sort by
filing date. The catalog counts include all stored extraction versions; use a
processing set for analysis of a single version. A company that files together
with its subsidiaries may be listed under one of them; see
[combined filings](#combined-filings).

A local development database contains only what you have loaded into it;
creating it does not copy the shared AWS data.

The next time you want to use the database, open DBeaver, connect to the saved connection, and open **filing_catalog → Data** again.

### A5. Explore the individual tables

The filing list is a summary. To see the information behind it:

1. In the left-hand panel, open **your connection → Databases → sec_filings → Schemas → sec → Tables**. If your connection does not show a Databases folder, go directly to **Schemas → sec → Tables**.
2. Double-click a table name, such as **companies**.
3. Click its **Data** tab to see the rows.

Clicking the small arrow beside a table expands details such as its columns. To view the actual records, double-click the table's name and choose **Data**.

| Table | What you will find there |
| --- | --- |
| **companies** | Company names, stable SEC CIKs, and current display tickers where available |
| **filings** | The reports each company filed, including dates and reference numbers |
| **source_documents** | Details and source links for the original files belonging to each report |
| **reports** | Processed text extracted from the original documents |
| **chunks** | Smaller sections of that text, used to find and cite specific passages |
| **financial_facts** | Individual financial figures, such as revenue, with their dates, units, and sources |
| **financial_tables** | Extracted financial statement tables |
| **financial_table_facts** | Links showing which financial figures belong to which statement tables |
| **report_sections**, **section_types** | Named report sections, topic labels, source locations, and validation status |
| **filing_processing_sets**, **preferred_processing_sets** | Exact extraction versions, coverage and checks; optional preferred choices for browsing |
| **source_processing_sets**, **preferred_source_processing_sets** | The same for `tables-v4` and later profiles, and which of those sets is published |
| **source_tagging_defects** | Company tagging errors: what the page prints beside what the XBRL tag claims |
| **table_cells**, **cell_fact_links** | Statement cells and their links to source XBRL facts |
| **cell_source_observations** | Evidence for source-only statement markers that are not invented financial facts |
| **issuer_successions** | Verified links between current and predecessor issuers |
| **schema_migrations** | The database's technical update history; you can skip this when browsing the data |

One company can have many filings, and each filing can have several source
documents. Related tables hold its text, sections, statements, facts, and
citations. `companies` also includes related registrants and predecessors, so
its row count need not equal the number of companies in the index snapshot.

Columns ending in **`_id`** connect related records. For example, a filing's **company_id** matches the **id** of its company, and a source document's **filing_id** matches the **id** of its filing. These long identifiers let the database keep the relationships clear.

#### Trace a company report to its sources

1. Open **companies → Data** and find a company, for example Microsoft (`MSFT`, CIK `0000789019`).
2. Open **filing_catalog → Data** and filter by that CIK. Choose a 10-K or 10-Q and note its accession number and filing ID.
3. Find that filing's rows in **filing_processing_sets** and note the selected source IDs and extraction versions.
4. Open **source_documents → Data** and filter by the filing ID. **source_url** points to each original SEC document.
5. Use **fact_provenance** for values and sources, **chunk_citations** for text and citations, or **financial_tables.readable_text** for statements. Apply the filing and processing-version filters from step 3.

When reading a financial figure, keep its **unit and period** beside it. `numeric_value` is stored in the fact's own unit, so a plain USD fact is in dollars even when the statement prints millions: Microsoft's revenue for January–March 2026 is stored as 82,886,000,000 and printed as 82,886. A three-month amount differs from a nine-month amount even when both end on the same date, and a balance-sheet amount is measured on `instant_date`, not over a period. Parentheses in statement text mean a negative amount, and NULL is not zero. If you see **Permission denied**, ask the administrator for access to the specific table or view.

### A6. Understand the tabs and refresh the data

When you open a table, DBeaver provides different ways to look at it:

| Tab or button | What it does |
| --- | --- |
| **Data** | Shows the actual records in rows and columns. Use this for everyday browsing. |
| **Properties** | Describes the table: its column names, data types, and other settings. |
| **Diagram** | Shows how the table relates to other tables. |
| **Refresh / F5** | Reloads the information, for example after another team has added records. |

If you opened **chunks** and only see a list of column names such as `id`, `filing_id`, and `text`, you are looking at **Properties**. Select **Data** to switch to the records themselves.

### A7. Run a SQL query and export results

1. Select your saved shared-database connection in the left-hand panel.
2. Choose **SQL Editor → New SQL Editor** from the top menu. Some versions label this **New SQL Script**. Check that the editor is using your shared connection and database `sec_filings`. See [DBeaver's SQL editor guide](https://dbeaver.com/docs/dbeaver/SQL-Editor/).
3. Paste the statements below. Highlight the first statement, including its semicolon, and choose **SQL Editor → Execute SQL Statement**. Repeat for the second statement. On Windows, **Ctrl+Enter** runs the selected statement. See [SQL execution](https://dbeaver.com/docs/dbeaver/SQL-Execution/).

```sql
SELECT current_database() AS database_name, current_user AS username;

SELECT company_name, ticker, cik, form, filing_date, accession_number,
       reporting_period_end, source_document_count
FROM sec.filing_catalog
WHERE cik = '0000789019'
ORDER BY filing_date DESC, accession_number DESC
LIMIT 20;
```

**Expected result:** the first query shows `sec_filings` and your assigned
username. The second lists up to 20 Microsoft filings, newest first. Substitute
another company's CIK to browse its reports. Both statements only read data.

To save query results as a CSV:

1. Right-click inside the result grid and choose **Export Data**.
2. Select **CSV**, then **Next**. Review the columns and extraction options. Choose **Query the database** to export the complete query result; **Use fetched rows** includes only rows already loaded in the grid. Leave **Selected rows only** off unless you want a subset.
3. Continue through the format options, choose a local folder and a new filename, then click **Finish** on the final page. See [DBeaver's export guide](https://dbeaver.com/docs/dbeaver/Data-export/).

A CSV is a snapshot saved on your computer. Editing it does not update the database, and new database records do not appear in an existing CSV. Rerun the query and export again when you need a fresh copy.

## Option B: Connect directly from Python

Choose this option to query the database inside your Python workflow. Have your [database credentials](#database-credentials) ready, then start at B1; you can skip Option A entirely. The project's `connect()` helper uses `psycopg` to connect directly to PostgreSQL and reads your connection settings from `.env.aws`.

The examples below read data for analysis. Saving processed results back to the shared database requires separate write access from Michael.

### B1. Set up Python

Get a local copy of this repository and install [uv](https://docs.astral.sh/uv/getting-started/installation/). Open a terminal in the repository root: the folder containing `readme.md` and `pyproject.toml`. Run:

```powershell
uv sync --locked
```

This prepares the project's `.venv` environment using the pinned Python 3.12.14 and locked packages, including `psycopg` for PostgreSQL and `pandas` for working with tables. [uv runs project commands in this environment](https://docs.astral.sh/uv/guides/projects/), so you do not need to activate it manually when using `uv run` below.

### B2. Save your connection settings

On Windows, run these commands in PowerShell to save the AWS certificate inside the repository. If the file is already there, keep it.

```powershell
New-Item -ItemType Directory -Force .cache\aws-rds | Out-Null
if (-not (Test-Path .cache\aws-rds\us-east-1-bundle.pem)) {
    Invoke-WebRequest -Uri 'https://truststore.pki.rds.amazonaws.com/us-east-1/us-east-1-bundle.pem' -OutFile .cache\aws-rds\us-east-1-bundle.pem
}
```

Create **`.env.aws`** in the repository root with the content below. Replace the username and password placeholders with your own credentials. If you already have a working `.env.aws`, keep its settings.

```dotenv
PGHOST=sec-filings.cghyw6082mug.us-east-1.rds.amazonaws.com
PGPORT=5432
PGDATABASE=sec_filings
PGUSER=YOUR_DATABASE_USERNAME
PGPASSWORD=CHANGE_ME
PGSSLMODE=verify-full
PGSSLROOTCERT=.cache/aws-rds/us-east-1-bundle.pem
```

If you already downloaded the certificate for DBeaver, you can reuse it: set `PGSSLROOTCERT` to its full path, such as `C:/Users/YourName/Documents/Database Access/us-east-1-bundle.pem`. Keep `verify-full` enabled. Values in this file are literal; do not add shell variables or inline comments. `.env.aws` and `.cache/` are ignored by Git. Keep passwords out of Python files, notebooks, and screenshots.

Use the same host, port, database, and personal login as DBeaver if you use both tools. The DBeaver `jdbc:postgresql://...` URL is not a Python connection setting; use the separate `PG*` fields shown above.

### B3. Run your first query

Save the following as **`database_workflow.py`** in the repository root. It finds
Microsoft's latest quarterly filing with a passed processing set and loads that
set's financial facts into a pandas DataFrame. It uses the preferred set when
available, otherwise the most recently stored passed set, and prints the choice
so you can inspect its version and coverage. Filings loaded only by `tables-v4`
or a later profile are recorded in `sec.source_processing_sets` and are not
covered by this example. For Microsoft's latest 10-Q the example prints the
earlier `filing-import-v3` set, while `finance.filing` now serves `automated-v8`
for the same filing. Both point at the same `facts-v1` rows, so the facts are
identical.

```python
import pandas as pd
from psycopg.rows import dict_row
from sec_pipeline.database import connect

cik = "0000789019"  # Change this to another company's SEC CIK.
form = "10-Q"       # Use "10-K" for an annual report.

with connect(".env.aws", row_factory=dict_row) as conn:
    conn.execute("SET TRANSACTION READ ONLY")
    print(conn.execute(
        "SELECT current_database() AS database_name, current_user AS username"
    ).fetchone())

    filing = conn.execute("""
        SELECT f.id AS filing_id, c.name AS company_name, c.cik, c.ticker,
               f.form, f.filing_date, f.accession_number, f.reporting_period_end,
               p.set_key, p.coverage, p.fact_source_document_id,
               p.fact_extraction_version
        FROM sec.filings AS f
        JOIN sec.companies AS c ON c.id = f.company_id
        JOIN sec.filing_processing_sets AS p ON p.filing_id = f.id
        LEFT JOIN sec.preferred_processing_sets AS preferred
            ON preferred.filing_id = f.id
        WHERE c.cik = %s AND f.form = %s AND p.validation_status = 'passed'
          AND p.fact_source_document_id IS NOT NULL
        ORDER BY f.filing_date DESC,
                 (p.id = preferred.processing_set_id) DESC NULLS LAST,
                 p.created_at DESC, f.accession_number DESC, p.set_key
        LIMIT 1
    """, (cik, form)).fetchone()
    if filing is None:
        raise RuntimeError("No matching filing with a passed fact selection was found.")
    print(filing)

    cursor = conn.execute("""
        SELECT fact_id, concept_namespace, concept_name, label, numeric_value,
               unit, period_kind, period_start, period_end, instant_date,
               dimensions, occurrence_key, accession_number, extraction_version,
               source_url, sha256
        FROM sec.fact_provenance
        WHERE filing_id = %s AND source_document_id = %s AND extraction_version = %s
        ORDER BY concept_name, period_start, period_end, instant_date, occurrence_key
    """, (filing["filing_id"], filing["fact_source_document_id"],
          filing["fact_extraction_version"]))
    facts = pd.DataFrame.from_records(
        cursor.fetchall(), columns=[column.name for column in cursor.description]
    )

print(f"Loaded {len(facts)} financial facts")
print(facts[["concept_name", "numeric_value", "period_start", "period_end"]].head())
```

Run it from the repository root:

```powershell
uv run --locked python database_workflow.py
```

**Expected result:** the script prints your connection identity, the selected
filing and processing set, and its financial-fact count. The count depends on
that filing and version; there is no fixed 24-row sample limit. The connection
closes when the `with` block ends, while `facts` remains available for analysis.
`SET TRANSACTION READ ONLY` prevents this example from changing database records.

The [`dict_row` option](https://www.psycopg.org/psycopg3/docs/api/rows.html#psycopg.rows.dict_row) gives each result column a name. The `%s` markers pass values separately from SQL; keep using [query parameters](https://www.psycopg.org/psycopg3/docs/basic/params.html) when changing the company or report type. Do not build queries with f-strings or string concatenation. For a reproducible analysis, record the printed accession and processing-set key and select that exact set on subsequent runs.

### B4. Use the results in your workflow

Add analysis below the query in the same script. For example, inspect USD
duration facts ending on the selected report's period-end date:

```python
def is_usd(unit):
    return (
        isinstance(unit, dict)
        and unit.get("numerator") == ["{http://www.xbrl.org/2003/iso4217}USD"]
        and unit.get("denominator") == []
    )


period_usd = facts.loc[
    facts["unit"].apply(is_usd)
    & facts["period_kind"].eq("duration")
    & facts["period_end"].eq(filing["reporting_period_end"])
]
print(period_usd[["concept_name", "numeric_value", "period_start", "period_end", "dimensions"]])
```

Financial values arrive as Python `Decimal` values to preserve precision. The
same end date can have quarterly, year-to-date, and annual durations; check
`period_start` before comparing or combining values. Keep units, dimensions, and
sources beside each amount. Different concepts or dimensions should not be added
together automatically. Missing values are not zero.

For a local CSV, append this to the same script:

```python
from pathlib import Path

Path("data/processed").mkdir(parents=True, exist_ok=True)
filename = f"{filing['cik']}-{filing['accession_number']}-{filing['fact_extraction_version']}.csv"
facts.to_csv(Path("data/processed") / filename, index=False, mode="x")
```

The export folder is ignored by Git. `mode="x"` prevents overwriting an existing file; choose a new filename for another export. The CSV is a local copy and does not update PostgreSQL. It stores structured fields such as units and dimensions as text; use the DataFrame for calculations that need those fields.

In VS Code, select this repository's `.venv\Scripts\python.exe` interpreter on Windows. In a notebook, use a kernel backed by the same environment. Keep the working directory at the repository root so the settings and certificate paths resolve correctly.

For other tasks, query `sec.chunk_citations` for text and citations or
`sec.financial_tables` for statements, filtering to the selected report or
table-source ID and version. The [database browsing queries](docs/database-browsing-queries.sql)
show the relevant joins. For writing extracted results, use the
[loader contracts and transactions](docs/database.md#python-transactions) with
an approved write-capable account.

### B5. Troubleshoot Python connections

| What you see | What to do |
| --- | --- |
| **`uv` is not recognized** | Install uv using the link above, then open a new terminal. |
| **`ModuleNotFoundError`** | Run `uv sync --locked` in the repository root, then use `uv run --locked python database_workflow.py`. Check the interpreter or notebook kernel if running from an editor. |
| **Set a non-placeholder password** | Replace `CHANGE_ME` in `.env.aws` and check that the file is in your working directory. |
| Python connects to the wrong database | Use `connect(".env.aws")`; plain `connect()` uses the local `.env`. Existing process `PG*` environment variables override matching file settings. `DATABASE_URL` is not read by this helper. |
| **Certificate error**, **timeout**, or **authentication failed** | Check the certificate path, host, port, and assigned credentials. The connection troubleshooting below also applies to Python. |
| No matching filing is found, or **0 facts** are returned | Check the CIK, report type, connection target, and available processing sets. A local database contains only the data loaded into that instance. |
| **Permission denied** when writing | Personal reader accounts allow queries. Ask Michael for the appropriate loader access before writing shared results. |

## Use DBeaver and Python together

1. Use DBeaver to inspect the tables and test a small `SELECT` query. Note the filing, extraction version, units, and periods you selected.
2. Set up Python separately using Option B and the same database credentials. You can point both tools to the same certificate file.
3. Put the query inside `conn.execute(...)` in your script. Replace values that change, such as accession numbers, with `%s` placeholders and pass their values separately, as shown in B3. In DBeaver, use actual quoted values as shown in A7; `%s` placeholders belong to the Python driver.
4. Compare the results using the same filters. Once they match, run the Python script whenever you need updated data; DBeaver can be closed.

For occasional manual work, a DBeaver CSV export may be enough. For a repeatable workflow, query from Python so each run reads the database directly. In either case, local DataFrames and exported files keep their existing contents until you query or export again. Changing a DataFrame does not write changes back to PostgreSQL.

## Connection troubleshooting

| What you see | What to do |
| --- | --- |
| **Invalid JDBC URL** | In DBeaver, **Host** takes the server address alone; **URL** takes the full `jdbc:postgresql://...:5432/sec_filings` value from A2. Python uses the `PG*` settings from B2. |
| The connection keeps waiting or says **timed out** | Check the host and port from A2 or B2. Your Wi-Fi, VPN, or local firewall may block database connections. Send Michael the error and network context so he can check the connection and RDS status; individual IPv4 approval is not required. |
| **Password authentication failed** | Check that you used the database username and password provided to you. Ask the administrator to check your login if it still fails. |
| A **certificate** or **SSL** error | Check the certificate's saved location: DBeaver selects it in the SSL tab; Python uses `PGSSLROOTCERT`. Use the host address exactly as shown above and keep `verify-full` enabled. |
| **Permission denied** | You connected, but your login is not allowed to open that item. Send its name to the administrator. |
| You cannot find **sec** or **filing_catalog** | Check that you opened `sec_filings`, then **Schemas → sec → Views**. Ask the administrator if it is missing. |
| The new tables or views are missing in DBeaver | Refresh **Schemas → sec**, then its **Tables** and **Views** folders. Ask the administrator to check this database's migration ledger; local and shared databases are separate instances. |
| Preferred catalogs contain no rows | Check `filing_overview.set_key`. NULL means no preferred processing set is selected yet; ask the administrator to run `sec-db prefer-validated`. Meanwhile, browse all versions through `fact_provenance`, `chunk_citations`, and `financial_tables`, using explicit filing/source/version filters. |
| A filing has sections and facts but no statements | Its set is `filing-import-v3-text`: the statement tables could not be extracted reliably, so only facts and text were loaded. `filing_overview.configuration->'tables_unavailable'` gives the reason. Such filings are read again after parser fixes, so statements may appear later under a `filing-import-v3` set. |
| A company such as Duke Energy or Southern Company shows no filings | Its reports are filed together with subsidiaries and are listed under one of them. See [combined filings](#combined-filings). |
| A company's ticker is NULL | Its profile may need a ticker refresh, or the issuer may have no current SEC mapping. Check the CIK and the [ticker guide](docs/company-tickers.md); do not infer a parent or successor ticker. |
| Other views contain no rows | Press **F5**, clear old filters, and confirm the shared RDS connection. Check the requested filing and processing set. A local database is not automatically synchronized with AWS. |

When asking for help, include the error message and which step you reached. Keep your password out of messages and screenshots.

## For developers and administrators

On the ingest machine, the saved queue shows what the loader recorded for each
filing:

```powershell
uv run --locked python scripts/backfill_sec.py --status --universe data/backfill/2026-10-13/universe.json --state data/backfill/2026-10-13/queue.json --since 2021-10-13 --until 2026-10-13
```

Queue and source files are local operational artifacts, not data automatically
provided to every reader by cloning this repository. Live database counts and
processing-set coverage should be checked separately. Completion means every
in-scope accession is accounted for at the intended destination and processing
version; a successful small batch or one passing parser check does not establish
that condition. Review-required records retain their explicit quality flags.

For counts reconciled against the database, use the read-only
`scripts/report_backfill_status.py`, described under
[receiving-database reconciliation](docs/automated-backfill.md#receiving-database-reconciliation-read-only).
Its `review_required` count is not a count of bad data. It includes every
text-only filing and every filing the queue marks as read by an earlier parser
revision, and those stay served as stored.

### Loading and re-importing

The October 13 queue has no filing left that was never attempted. Further
loading is one of three things:

- **Re-import after a parser fix.** A filing stored as text only is not retried
  automatically. Read it again from the archived sources with `--replay`, as
  described under
  [when statement tables fail](docs/automated-backfill.md#when-statement-tables-fail).
  A filing that passes is stored as a separate `filing-import-v3` set.
- **Load under `tables-v8`.** A filing that fails `tables-v3` only because of a
  company tagging error is loaded from a separate queue,
  `data\backfill\2026-11-18-flagged-v8\queue.json`, and then published with
  `scripts/publish_reviewed_queue.py`. 219 filings have been published from
  that queue. Before publishing, look at the flagged cells of each statement
  column. A column with more than two flagged cells usually means a misread
  header, as in the [Qualcomm report](#one-qualcomm-report-with-wrongly-flagged-amounts).
- **A new filing window.** Filings submitted after October 13, 2026 need a new
  dated membership snapshot and a new queue.

The shared database is a `db.t4g.micro` instance, and it limits the pace, not
the ingest machine or the SEC. Since November 18 it runs with `shared_buffers`
at 46 MiB, and on that setting three workers loaded about 530 filings an hour.
Three is the most that has been tried. The volume is 70 GiB and the loads ran
with `-MaxDatabaseGiB 55`. Watch CloudWatch `EBSByteBalance%` and
`EBSIOBalance%` while a load runs, and stop the workers before either runs low.
A stalled database does not make the workers exit, so a log that goes quiet is
the sign. The instance also borrows CPU credits under load, and AWS bills for
them once the free surplus is used up. See
[several workers at once](docs/automated-backfill.md#several-workers-at-once)
and the [instance settings](docs/aws-deployment.md#current-instance-settings).

To make loaded filings appear in the preferred browsing views, select each
filing's best passed set. Filings that already have a preferred set keep it;
`--dry-run` only counts the selections:

```powershell
uv run --locked sec-db --env-file .env.aws prefer-validated --set-key filing-import-v3
```

Because an existing choice is kept, a filing selected while it was text only
stays on that set after a later reading stores its statements, and
`finance.filing` keeps serving the text-only set. For that reason the command
above leaves `filing-import-v3-text` out. At the November 19 check no filing
had an explicit choice of a text-only set. To move a pinned filing to its new
set:

```powershell
uv run --locked sec-db --env-file .env.aws prefer-processing-set --filing-id FILING_UUID --set-id NEW_SET_UUID
```

### Processing profiles

`--tables-version` selects a profile in `backfill_sec.py` and
`check_backfill_ready.py`. `publish_reviewed_queue.py` takes no version option;
it reads the versions each queue entry recorded at load time. Every profile
uses `facts-v1`. Use one profile for a whole queue.

| Profile | `--tables-version` | Reports / chunks | Migrations | Shortlist filings accepted |
| --- | --- | --- | --- | ---: |
| `filing-import-v3`, with the `filing-import-v3-text` fallback | `tables-v3` | `report-v1` / `paragraph-v1` | 001–009 | not measured here |
| `filing-import-v4` | `tables-v4` | `report-v1` / `paragraph-v1` | 001–009 | not measured here |
| `corrected-layout-v5` | `tables-v5` | `report-v2` / `paragraph-v1` | 001–015 | superseded by V6 |
| `reviewed-layout-v6` | `tables-v6` | `report-v3` / `paragraph-v2` | 001–015 | 227, 225 publishable |
| `audited-layout-v7` | `tables-v7` | `report-v4` / `paragraph-v2` | 001–016 | 227, 225 publishable |
| `flagged-layout-v8` | `tables-v8` | `report-v4` / `paragraph-v2` | 001–017 | 233 |

The S&P 500 backfill launchers (`run_backfill.ps1`, `start_backfill.ps1`,
`start_parallel_backfill.ps1`) and the default preflight still cover only the
October 13 `tables-v3` queue. For another profile or queue, pass
`--tables-version`, `--state`, `--universe`, `--since`, and `--until`
explicitly. The [profile upgrade guide](docs/reviewed-layout-upgrade.md)
describes what each profile changes and the rollout sequence.

Since November 18, `tables-v3` also accepts a set of statement layouts when the
printed page and the filing's XBRL tags corroborate each other. `tables-v4` to
`tables-v7` produce what they produced before. `tables-v8` uses these readings
only for a filing its own reading rejects, and marks each table read that way.
See
[layouts accepted on corroboration](docs/automated-backfill.md#layouts-accepted-on-corroboration).

Three rules apply to any upgrade of a populated database:

- **Check before migrating.** `sec-db migrate` applies every pending packaged
  migration in one batch. Run the read-only `scripts/check_upgrade_ready.py`
  first; it reports the migration ledger, the pending batch, and the effect on
  readers.
- **Load from the original archive.** SEC adds a script tag with a random path
  to every HTML page it serves, so a page downloaded again never matches the
  bytes the database registered, and the load rejects it. Run filing commands
  with `--offline` on the machine that holds the originally archived files.
- **Publish explicitly.** `scripts/publish_reviewed_queue.py` has `plan`,
  `publish`, and `rollback` steps. A loaded set is not served until it is
  published.

Every pull request and every push to `main` runs the **Database contracts**
workflow. It applies all migrations to a disposable PostgreSQL 17 database, then
runs the reader-permission, publication and rollback, ingestion, and replay
tests along with the rest of the suite.

### Guides

Using the database:

- [Financial browsing views, definitions, and example queries](docs/database-finance.md)
- [Fiscal year and fiscal period labels from DEI, and their checks](docs/fiscal-labels.md)
- [Report sections, processing sets, and database browsing](docs/database-browsing.md)
- [SQL browsing examples](docs/database-browsing-queries.sql)
- [Company ticker refresh and existing-record updates](docs/company-tickers.md)
- [Python access, SQL examples, and project commands](docs/developer-usage.md)
- [GitHub tutorial: personal branches, commits, and pull requests to main](docs/github-tutorial.md)

Ingestion, upgrades, and operations:

- [Automated discovery, import, resumption, statement layouts, and status reports](docs/automated-backfill.md)
- [Shortlist acquisition and Exhibit 21](docs/shortlist-acquisition.md)
- [Profile upgrade: V6, V7, and V8, reader behavior, and rollout sequence](docs/reviewed-layout-upgrade.md)
- [Database structure and local setup](docs/database.md)
- [AWS deployment and maintenance](docs/aws-deployment.md)

Pipeline components:

- [Financial fact extraction and shortlist coverage](docs/financial-facts.md)
- [Financial table extraction](docs/financial-tables.md)
- [Chunking and citations](docs/chunking.md)
- [Processing workflow, dry runs, and the import transaction](docs/processing-workflow.md)
- [Financial table lineage, DOM section mapping, and draft shared table ID adapter](docs/financial-table-relations.md)
- [Table citation integration and its deployment gate](docs/table-citation-deployment.md)

Validation evidence:

- [Report section audit of the 233 shortlist filings](docs/report-section-validation.md)
- [Fact coverage of the 233 shortlist filings](docs/validation/fact-coverage-2021-2026.md)
- [Fiscal labels of the six GraphRAG priority companies](docs/validation/fiscal-labels-graphrag-2021-2026.md)
- [Historical table relationship validation, candidate scope and source requirements](docs/historical-table-validation.md)
- [NetApp source-tagging review](docs/ntap-source-review.md)

This is a QMSS practicum project using public SEC filings. Source provenance,
version selection, and validation evidence remain attached to the extracted
data so downstream analysis can trace a value or passage to its original report.
