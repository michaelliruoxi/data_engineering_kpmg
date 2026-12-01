"""finance.filing_fiscal (migrations 018 and 019) agrees with sec_pipeline.fiscal_labels on stored facts.

Opt-in: set SEC_DB_TEST=1 and SEC_DB_TEST_DATABASE to a migrated dedicated *_test
database. Every test runs in one transaction that is rolled back.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from uuid import UUID

import psycopg
from psycopg import sql
import pytest

from sec_pipeline import database as db
from sec_pipeline import fiscal_labels as fl
from sec_pipeline.catalog import ProcessingSetInput, store_processing_set
from tests.test_catalog_postgres import local_test_options
from tests.test_fiscal_labels import CALENDARS, CONTRADICTIONS, WMT, cover

VIEW_FIELDS = ("fiscal_status", "fiscal_issues", "fiscal_label", "fiscal_year", "fiscal_period", "dei_fiscal_year",
               "dei_fiscal_period", "dei_document_type", "dei_period_end", "dei_current_fiscal_year_end")


@pytest.fixture
def conn():
    if os.environ.get("SEC_DB_TEST") != "1":
        pytest.skip("Dedicated local PostgreSQL checks are opt-in.")
    connection = psycopg.connect(**local_test_options())
    try:
        with connection.transaction(force_rollback=True):
            if connection.execute("SELECT to_regclass('finance.filing_fiscal')").fetchone()[0] is None or (
                    connection.execute("SELECT 1 FROM sec.schema_migrations WHERE name='019_fiscal_label_rules.sql'")
                    .fetchone() is None):
                raise RuntimeError("Migrate the dedicated local test database through migration 019 first.")
            yield connection
    finally:
        connection.close()


def add_filing(conn, *, cik=WMT, form="10-Q", end="2026-04-30", accession=None, version="facts-v1",
               facts=(), seal=True, amendment_of=None, filed=date(2026, 11, 1)):
    company = db.register_company(conn, db.CompanyInput(cik=cik, name="Fiscal label fixture", ticker="FISC"))
    filing = db.register_filing(conn, db.FilingInput(
        company_id=company,
        accession_number=accession or (f"{cik}-{end[2:4]}-{end[5:7]}{end[8:]}01" if end else f"{cik}-00-000001"),
        form=form, filing_date=filed, reporting_period_end=date.fromisoformat(end) if end else None,
        amendment_of_id=amendment_of))
    source = db.register_source_document(conn, db.SourceDocumentInput(
        filing_id=filing, role="extracted_xbrl_instance", source_url=f"https://example.invalid/{filing}.xml",
        local_path=f"fiscal-fixture/{filing}.xml", sha256=f"{abs(hash(str(filing))):064x}"[-64:], size_bytes=1,
        retrieved_at=datetime(2026, 11, 30, tzinfo=timezone.utc)))
    store(conn, filing, source, version, facts)
    if seal:
        seal_version(conn, filing, source, version)
    return filing, source


def store(conn, filing, source, version, facts):
    # Every fact version also holds one financial fact, so that a version without DEI facts exists.
    rows = list(facts) + [{"occurrence_key": "assets", "concept_namespace": "http://fasb.org/us-gaap/2025",
                           "concept_name": "Assets", "raw_value": "1", "is_nil": False, "dimensions": [],
                           "period_kind": "instant", "period_start": None, "period_end": None,
                           "instant_date": date(2026, 4, 30), "source_reference": {}}]
    for row in rows:
        db.store_fact(conn, db.FactInput(
            filing_id=filing, source_document_id=source, extraction_version=version,
            occurrence_key=row["occurrence_key"], concept_namespace=row["concept_namespace"],
            concept_name=row["concept_name"], period_kind=row["period_kind"], raw_value=row["raw_value"],
            numeric_value=Decimal(1) if row["concept_name"] == "Assets" else None,
            unit={"numerator": ["{http://www.xbrl.org/2003/iso4217}USD"], "denominator": []}
            if row["concept_name"] == "Assets" else None,
            is_nil=row["is_nil"], period_start=row["period_start"], period_end=row["period_end"],
            instant_date=row["instant_date"], dimensions=row["dimensions"], source_reference=row["source_reference"]))


def seal_version(conn, filing, source, version, key="fiscal-fixture"):
    return store_processing_set(conn, ProcessingSetInput(
        filing_id=filing, set_key=key, fact_source_document_id=source, fact_extraction_version=version,
        coverage={"facts": "complete", "tables": "absent", "reports": "absent", "chunks": "absent"},
        validation_status="passed", validation={"checks": {"fixture": True}}, configuration={"fixture": True}))


def view_row(conn, filing):
    with conn.cursor(row_factory=psycopg.rows.dict_row) as cursor:
        [row] = cursor.execute("SELECT * FROM finance.filing_fiscal WHERE filing_id=%s", (filing,)).fetchall()
    return row


def view_outcome(row):
    return {key: (row[key].isoformat() if isinstance(row[key], date) else row[key]) for key in VIEW_FIELDS}


def python_outcome(result):
    return {key: result[key] for key in (
        "status", "issues", "fiscal_label", "fiscal_year", "fiscal_period", "dei_fiscal_year", "dei_fiscal_period",
        "dei_document_type", "dei_period_end", "dei_current_fiscal_year_end")}


def scope(*ciks):
    return {"since": "2021-01-01", "until": "2026-12-31", "forms": ["10-K", "10-Q", "10-Q/A", "10-QT"],
            "companies": [{"ticker": f"T{index}", "cik": cik} for index, cik in enumerate(ciks)]}


def database_report(conn, *ciks):
    collected = fl.read_database(conn, scope(*ciks))
    return fl.build_report(scope(*ciks), collected, source="test"), collected


@pytest.mark.parametrize("facts,form,end,issues,status", CONTRADICTIONS)
def test_view_and_python_agree_on_every_contradiction(conn, facts, form, end, issues, status):
    filing, _ = add_filing(conn, form=form, end=end, facts=facts or (), seal=facts is not None)
    row = view_row(conn, filing)
    assert (row["fiscal_status"], row["fiscal_issues"]) == (status, issues)
    report, _ = database_report(conn, WMT)
    [found] = [f for f in report["filings"] if f["filing_id"] == str(filing)]
    assert dict(zip(VIEW_FIELDS, python_outcome(found).values())) == view_outcome(row)


@pytest.mark.parametrize("year,period,form,start,end,label", CALENDARS)
def test_view_labels_week_based_calendars_like_python(conn, year, period, form, start, end, label):
    filing, _ = add_filing(conn, form=form, end=end,
                           facts=cover(year, period, start=start, end=end, document_type=form))
    row = view_row(conn, filing)
    assert (row["fiscal_label"], row["fiscal_status"], row["fiscal_issues"]) == (label, "passed", [])
    assert row["fiscal_label_version"] == fl.LABEL_VERSION and len(row["dei_fact_ids"]) == 5


def test_view_and_python_agree_on_a_mislabelled_company_sequence(conn):
    quarters = [("2026", "Q1", "10-Q", "2025-02-01", "2025-04-30"), ("2026", "Q2", "10-Q", "2025-02-01", "2025-07-31"),
                ("2026", "Q3", "10-Q", "2025-02-01", "2025-10-31"), ("2026", "FY", "10-K", "2025-02-01", "2026-01-31"),
                ("2026", "Q1", "10-Q", "2026-02-01", "2026-04-30")]  # the next first quarter, tagged fiscal 2026
    filings = [add_filing(conn, form=form, end=end, facts=cover(year, period, start=start, end=end, document_type=form))[0]
               for year, period, form, start, end in quarters]
    amended = add_filing(conn, form="10-Q/A", end="2025-04-30", accession=f"{WMT}-26-999999", amendment_of=filings[0],
                         facts=cover("2026", "Q1", start="2025-02-01", end="2025-04-30", document_type="10-Q/A"))[0]
    rows = {row: view_row(conn, row) for row in filings + [amended]}
    assert [rows[f]["fiscal_issues"] for f in filings] == [
        ["duplicate_fiscal_label"], [], [], ["fiscal_sequence_out_of_order"],
        ["duplicate_fiscal_label", "fiscal_sequence_out_of_order"]]
    assert [rows[f]["fiscal_label"] for f in filings] == [None, "FY2026Q2", "FY2026Q3", None, None]
    assert (rows[amended]["fiscal_label"], rows[amended]["fiscal_issues"]) == ("FY2026Q1", [])
    report, _ = database_report(conn, WMT)
    for found in report["filings"]:
        assert dict(zip(VIEW_FIELDS, python_outcome(found).values())) == view_outcome(rows[UUID(found["filing_id"])])
    [company] = report["companies"]
    assert (company["duplicate_labels"], company["missing_labels"]) == (["FY2026Q1"], [])


def test_view_and_python_leave_a_self_contradicted_filing_out_of_the_company_comparison(conn):
    year = [("Q1", "10-Q", "2025-03-31"), ("Q2", "10-Q", "2025-06-30"), ("Q3", "10-Q", "2025-09-30"),
            ("FY", "10-K", "2025-12-31")]
    filings = [add_filing(conn, form=form, end=end, facts=cover("2025", period, start="2025-01-01", end=end,
                                                                 document_type=form, fiscal_year_end="--12-31"))[0]
               for period, form, end in year]
    # The next first quarter still carries last year's tags; fiscal 2025 cannot end near March 2027.
    stale = add_filing(conn, end="2026-03-31", facts=cover("2025", "Q1", start="2026-01-01", end="2026-03-31",
                                                           fiscal_year_end="--12-31"))[0]
    # A wrong document type says nothing about the year or period: that filing's label still counts
    # against the next quarter, which repeats it and is plausible on its own.
    other = add_filing(conn, end="2026-06-30", facts=cover("2026", "Q2", start="2026-01-01", end="2026-06-30",
                                                           document_type="10-K", fiscal_year_end="--12-31"))[0]
    twin = add_filing(conn, end="2026-09-30", facts=cover("2026", "Q2", start="2026-07-01", end="2026-09-30",
                                                          fiscal_year_end="--12-31"))[0]
    rows = {row: view_row(conn, row) for row in filings + [stale, other, twin]}
    assert [rows[f]["fiscal_issues"] for f in filings] == [[], [], [], []]
    assert [rows[f]["fiscal_label"] for f in filings] == ["FY2025Q1", "FY2025Q2", "FY2025Q3", "FY2025"]
    assert (rows[stale]["fiscal_issues"], rows[stale]["fiscal_label"]) == (["fiscal_year_implausible"], None)
    assert rows[other]["fiscal_issues"] == ["document_type_mismatch", "duplicate_fiscal_label"]
    assert (rows[twin]["fiscal_issues"], rows[twin]["fiscal_label"]) == (["duplicate_fiscal_label"], None)
    report, _ = database_report(conn, WMT)
    assert len(report["filings"]) == len(rows)
    for found in report["filings"]:
        assert dict(zip(VIEW_FIELDS, python_outcome(found).values())) == view_outcome(rows[UUID(found["filing_id"])])
    [company] = report["companies"]
    assert (company["duplicate_labels"], company["missing_labels"]) == (["FY2026Q2"], ["FY2026Q1"])


def test_filings_outside_the_window_still_take_part_in_the_company_comparison(conn):
    # Fiscal 2021's third quarter, filed in 2020, and the next first quarter tagged with the same label.
    earlier = add_filing(conn, end="2020-10-31", filed=date(2020, 12, 1),
                         facts=cover("2021", "Q3", start="2020-02-01", end="2020-10-31"))[0]
    later = add_filing(conn, end="2021-04-30", filed=date(2021, 6, 4),
                       facts=cover("2021", "Q3", start="2021-02-01", end="2021-04-30"))[0]
    assert view_row(conn, earlier)["fiscal_issues"] == view_row(conn, later)["fiscal_issues"] == ["duplicate_fiscal_label"]
    report, collected = database_report(conn, WMT)
    [found] = report["filings"]
    assert (found["filing_id"], found["issues"]) == (str(later), ["duplicate_fiscal_label"])
    assert [item["filing_id"] for item in collected["stored_dei"]] == [str(later)]
    [company] = report["companies"]
    assert (company["first_label"], company["duplicate_labels"]) == ("FY2021Q3", ["FY2021Q3"])


def test_the_served_version_decides_and_every_stored_version_is_audited(conn):
    filing, source = add_filing(conn, facts=cover("2026"), version="facts-v1", seal=False)
    store(conn, filing, source, "facts-v2", cover("2027"))
    seal_version(conn, filing, source, "facts-v2", key="newer")
    assert (view_row(conn, filing)["fiscal_label"], view_row(conn, filing)["fact_extraction_version"]) == (
        "FY2027Q1", "facts-v2")
    report, collected = database_report(conn, WMT)
    [found] = report["filings"]
    assert (found["fiscal_label"], found["served_extraction_version"]) == ("FY2027Q1", "facts-v2")
    assert {(v["extraction_version"], v["served"], v["label"]["dei_fiscal_year"]) for v in found["fact_versions"]} == {
        ("facts-v1", False, 2026), ("facts-v2", True, 2027)}
    assert fl._csv_row(found)["fact_versions_disagreeing"] is True
    # The stored-DEI export holds each version's raw facts with their locators and source.
    exported = {item["source"]["extraction_version"]: item for item in collected["stored_dei"]}
    assert exported["facts-v2"]["selection"]["served"] is True
    assert exported["facts-v2"]["source"]["id"] == str(source)
    assert {f["concept_name"] for f in exported["facts-v2"]["facts"]} == set(fl.DEI_FISCAL_CONCEPTS)
    json.dumps(collected["stored_dei"])


def test_a_filing_without_processed_facts_is_missing(conn):
    filing, _ = add_filing(conn, facts=cover(), seal=False)
    row = view_row(conn, filing)
    assert (row["fiscal_status"], row["fiscal_issues"], row["processing_set_id"]) == ("missing", ["no_fact_scope"], None)
    report, _ = database_report(conn, WMT)
    assert report["filings"][0]["issues"] == ["no_fact_scope"]


def test_reader_selects_both_fiscal_views_without_write_privileges(conn):
    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname='sec_reader'").fetchone() is None:
        pytest.skip("The dedicated database has no sec_reader role to verify.")
    add_filing(conn, facts=cover())
    for relation in ("finance.filing_fiscal", "sec.dei_fiscal_facts"):
        assert conn.execute("SELECT has_table_privilege('sec_reader',%s,'SELECT')", (relation,)).fetchone()[0]
        for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            assert not conn.execute("SELECT has_table_privilege('sec_reader',%s,%s)", (relation, privilege)).fetchone()[0]
    # Migration 010 grants the finance schema; USAGE on sec is the maintainer's grant on shared databases.
    readable = [("finance", "filing_fiscal")]
    if conn.execute("SELECT has_schema_privilege('sec_reader','sec','USAGE')").fetchone()[0]:
        readable.append(("sec", "dei_fiscal_facts"))
    with conn.transaction():
        conn.execute("SET LOCAL ROLE sec_reader")
        for schema, view in readable:
            assert conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, view))).fetchone()[0] > 0
        conn.execute("SET LOCAL ROLE NONE")
