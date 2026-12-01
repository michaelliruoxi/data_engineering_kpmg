"""Fiscal labels from DEI cover facts: per-filing checks, company sequences, archives and the CLI."""

from datetime import date
import json
from pathlib import Path
import re

import pytest

from sec_pipeline import fiscal_labels as fl

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEI = "http://xbrl.sec.gov/dei/2025"
WMT = "0000104169"


def fact(name, value, *, start="2026-02-01", end="2026-04-30", kind="duration", dimensions=None, nil=False,
         namespace=DEI, key=None, entity=WMT):
    return {"occurrence_key": key or f"{name}-{value}-{end}", "concept_namespace": namespace, "concept_name": name,
            "raw_value": None if nil else value, "is_nil": nil, "dimensions": dimensions or [],
            "period_kind": kind, "period_start": date.fromisoformat(start) if kind == "duration" else None,
            "period_end": date.fromisoformat(end) if kind == "duration" else None,
            "instant_date": date.fromisoformat(end) if kind == "instant" else None,
            "source_reference": {"context_ref": f"c-{end}", "xpath": "/*/*[1]",
                                 "entity": {"scheme": "http://www.sec.gov/CIK", "identifier": entity}}}


def cover(year="2027", period="Q1", *, start="2026-02-01", end="2026-04-30", document_type="10-Q",
          fiscal_year_end="--01-31", **options):
    """The five cover facts as Walmart files them for the quarter ended April 30, 2026."""
    return [fact(name, value, start=start, end=end, **options) for name, value in (
        ("DocumentFiscalYearFocus", year), ("DocumentFiscalPeriodFocus", period),
        ("DocumentPeriodEndDate", end), ("DocumentType", document_type),
        ("CurrentFiscalYearEndDate", fiscal_year_end)) if value is not None]


def filing(form="10-Q", end="2026-04-30", cik=WMT, **extra):
    return {"cik": cik, "ticker": "WMT", "form": form, "reporting_period_end": end, "amendment_of_id": None,
            "filing_date": "2026-05-29", "accession_number": f"{cik}-26-{abs(hash((form, end))) % 999999:06d}"} | extra


def test_walmart_quarter_takes_the_filers_own_fiscal_year():
    result = fl.label_filing(filing(), cover())
    assert (result["status"], result["issues"]) == ("passed", [])
    assert (result["fiscal_year"], result["fiscal_period"], result["fiscal_label"]) == (2027, "Q1", "FY2027Q1")
    assert result["dei_current_fiscal_year_end"] == "--01-31"
    assert {a["concept_name"] for a in result["assertions"]} == set(fl.DEI_FISCAL_CONCEPTS)


CALENDARS = [
    # Intel's 53-week fiscal 2022 and Western Digital's 14-week first quarter of fiscal 2026.
    ("2022", "FY", "10-K", "2021-12-26", "2022-12-31", "FY2022"),
    ("2026", "Q1", "10-Q", "2025-06-28", "2025-10-03", "FY2026Q1"),
    # A year to date context, and a quarter-only context, are both accepted for Q2.
    ("2026", "Q2", "10-Q", "2025-06-28", "2026-01-02", "FY2026Q2"),
    ("2026", "Q2", "10-Q", "2025-10-04", "2026-01-02", "FY2026Q2"),
    # A 52/53-week year closing in early January keeps the prior year's name.
    ("2021", "FY", "10-K", "2021-01-03", "2022-01-01", "FY2021"),
    # A year ending in early February may be named for the year it began (a retail convention).
    ("2024", "FY", "10-K", "2024-02-04", "2025-02-01", "FY2024"),
]


@pytest.mark.parametrize("year,period,form,start,end,label", CALENDARS)
def test_week_based_and_named_by_start_year_calendars_pass(year, period, form, start, end, label):
    result = fl.label_filing(filing(form, end), cover(year, period, start=start, end=end, document_type=form))
    assert (result["status"], result["fiscal_label"], result["issues"]) == ("passed", label, [])


CONTRADICTIONS = [
    (cover(year=None), "10-Q", "2026-04-30", ["fiscal_year_missing"], "missing"),
    (cover(period=None), "10-Q", "2026-04-30", ["fiscal_period_missing"], "missing"),
    (cover() + [fact("DocumentFiscalYearFocus", "2026", key="second")], "10-Q", "2026-04-30",
     ["fiscal_year_conflict"], "review_required"),
    (cover(year="FY27"), "10-Q", "2026-04-30", ["fiscal_year_invalid"], "review_required"),
    (cover(period="Q5"), "10-Q", "2026-04-30", ["fiscal_period_invalid"], "review_required"),
    (cover(period="FY"), "10-Q", "2026-04-30",
     ["form_period_mismatch", "context_length_mismatch", "fiscal_year_implausible"], "review_required"),
    (cover("2026", "Q4", start="2025-02-01", end="2026-01-31", document_type="10-K"), "10-K", "2026-01-31",
     ["form_period_mismatch"], "review_required"),
    (cover(document_type="10-K"), "10-Q", "2026-04-30", ["document_type_mismatch"], "review_required"),
    (cover(document_type=None), "10-Q", "2026-04-30", ["document_type_missing"], "review_required"),
    (cover(), "10-Q", "2026-05-01", ["period_end_mismatch"], "review_required"),
    # Without an SEC report date nothing outside the filing confirms its period end.
    (cover(), "10-Q", None, ["report_date_missing"], "review_required"),
    (cover(year="2027")[:2] + [fact("DocumentPeriodEndDate", "2026-02-31")] + cover()[3:], "10-Q", "2026-04-30",
     ["period_end_invalid"], "review_required"),
    (cover(year=None, period=None) + [fact("DocumentFiscalYearFocus", "2027", end="2026-03-31"),
                                      fact("DocumentFiscalPeriodFocus", "Q1", end="2026-03-31")],
     "10-Q", "2026-04-30", ["context_end_mismatch", "context_length_mismatch"], "review_required"),
    (cover(start="2025-12-01"), "10-Q", "2026-04-30", ["context_length_mismatch"], "review_required"),
    (cover("2026", "Q3", start="2026-01-01"), "10-Q", "2026-04-30", ["context_length_mismatch"], "review_required"),
    # A calendar-year filer whose first quarter of 2025 is tagged as fiscal 2024.
    (cover("2024", "Q1", start="2025-01-01", end="2025-03-31", fiscal_year_end="--12-31"), "10-Q", "2025-03-31",
     ["fiscal_year_implausible"], "review_required"),
    (cover("2025", "FY", start="2024-07-01", end="2025-06-30", document_type="10-K"), "10-K", "2025-06-30",
     [], "passed"),
    (cover("2024", "FY", start="2024-07-01", end="2025-06-30", document_type="10-K"), "10-K", "2025-06-30",
     ["fiscal_year_implausible"], "review_required"),
    (cover(entity="0000000001"), "10-Q", "2026-04-30", ["entity_mismatch"], "review_required"),
    ([], "10-Q", "2026-04-30", ["no_dei_facts"], "missing"),
    (None, "10-Q", "2026-04-30", ["no_fact_scope"], "missing"),
    (cover(document_type="10-QT"), "10-QT", "2026-04-30", ["unsupported_form"], "review_required"),
]


@pytest.mark.parametrize("facts,form,end,issues,status", CONTRADICTIONS)
def test_each_contradiction_withholds_the_label(facts, form, end, issues, status):
    result = fl.label_filing(filing(form, end), facts)
    assert (result["issues"], result["status"]) == (issues, status)
    if status != "passed":
        assert result["fiscal_label"] is result["fiscal_year"] is result["fiscal_period"] is None


def test_only_undimensioned_non_nil_facts_in_any_dei_release_count():
    facts = cover(namespace="http://xbrl.sec.gov/dei/2021q4") + [
        fact("DocumentFiscalYearFocus", "2026", key="subsidiary",
             dimensions=[{"kind": "explicit", "dimension": "dei:LegalEntityAxis", "member": "x:SubMember"}]),
        fact("DocumentFiscalYearFocus", None, nil=True, key="nil"),
        fact("DocumentFiscalYearFocus", "1999", namespace="http://example.com/extension/2026", key="extension"),
    ]
    result = fl.label_filing(filing(), facts)
    assert (result["status"], result["fiscal_label"]) == ("passed", "FY2027Q1")
    years = [a for a in result["assertions"] if a["concept_name"] == "DocumentFiscalYearFocus"]
    assert sorted((a["occurrence_key"], a["qualified"]) for a in years) == [
        ("DocumentFiscalYearFocus-2027-2026-04-30", True), ("nil", False), ("subsidiary", False)]
    dated = fl.label_filing(filing(), cover(namespace="https://xbrl.sec.gov/dei/2020-01-31"))
    assert dated["fiscal_label"] == "FY2027Q1"


def test_values_are_trimmed_and_amendments_accept_the_original_document_type():
    padded = [dict(f, raw_value=f" {f['raw_value']}\n") for f in cover()]
    assert fl.label_filing(filing(), padded)["fiscal_label"] == "FY2027Q1"
    amended = fl.label_filing(filing("10-Q/A"), cover())
    assert (amended["status"], amended["fiscal_label"]) == ("passed", "FY2027Q1")


def walmart_year(year, *, skip=(), relabel=None):
    """Walmart's fiscal `year` as four labelled original filings, in report order."""
    rows = []
    for period, start, end in (("Q1", f"{year - 1}-02-01", f"{year - 1}-04-30"),
                               ("Q2", f"{year - 1}-02-01", f"{year - 1}-07-31"),
                               ("Q3", f"{year - 1}-02-01", f"{year - 1}-10-31"),
                               ("FY", f"{year - 1}-02-01", f"{year}-01-31")):
        if period in skip:
            continue
        form = "10-K" if period == "FY" else "10-Q"
        tagged_year, tagged_period = (relabel or {}).get(period, (str(year), period))
        item = filing(form, end, accession_number=f"{WMT}-{end[2:4]}-{end[5:7]}{end[8:]}00",
                      filing_date=end) | fl.label_filing(
            filing(form, end), cover(tagged_year, tagged_period, start=start, end=end, document_type=form))
        rows.append(item)
    return rows


def test_a_complete_company_sequence_passes_and_reports_no_gaps():
    filings = walmart_year(2026) + walmart_year(2027)
    [company] = fl.check_sequences(filings)
    assert all(f["status"] == "passed" for f in filings)
    assert (company["first_label"], company["last_label"], company["missing_labels"]) == ("FY2026Q1", "FY2027", [])


def test_a_quarter_tagged_with_last_years_name_is_caught_by_its_neighbours():
    # The next first quarter, tagged as fiscal 2026: plausible on its own, so only the sequence shows it.
    filings = walmart_year(2026) + walmart_year(2027, skip=("Q2", "Q3", "FY"), relabel={"Q1": ("2026", "Q1")})
    assert filings[-1]["issues"] == []
    [company] = fl.check_sequences(filings)
    issues = {f["dei_period_end"]: f["issues"] for f in filings}
    assert issues == {
        "2025-04-30": ["duplicate_fiscal_label"], "2025-07-31": [], "2025-10-31": [],
        "2026-01-31": ["fiscal_sequence_out_of_order"],
        "2026-04-30": ["duplicate_fiscal_label", "fiscal_sequence_out_of_order"]}
    assert [f["status"] for f in filings] == ["review_required", "passed", "passed", "review_required",
                                              "review_required"]
    assert filings[0]["fiscal_label"] is None and filings[1]["fiscal_label"] == "FY2026Q2"
    assert company["duplicate_labels"] == ["FY2026Q1"]


def calendar_year(year, *, relabel=None):
    """A calendar-year filer's fiscal `year` as four labelled original filings, in report order."""
    rows = []
    for period, end in (("Q1", f"{year}-03-31"), ("Q2", f"{year}-06-30"), ("Q3", f"{year}-09-30"),
                        ("FY", f"{year}-12-31")):
        form = "10-K" if period == "FY" else "10-Q"
        tagged_year, tagged_period = (relabel or {}).get(period, (str(year), period))
        facts = cover(tagged_year, tagged_period, start=f"{year}-01-01", end=end, document_type=form,
                      fiscal_year_end="--12-31")
        rows.append(filing(form, end, accession_number=f"{WMT}-{end[2:4]}-{end[5:7]}{end[8:]}00", filing_date=end)
                    | fl.label_filing(filing(form, end), facts))
    return rows


def test_a_filing_its_own_facts_contradict_does_not_withhold_its_neighbours():
    # The first quarter of 2026 still carries last year's tags: fiscal 2025 cannot end near March 2027.
    filings = calendar_year(2025) + calendar_year(2026, relabel={"Q1": ("2025", "Q1")})[:1]
    assert filings[-1]["issues"] == ["fiscal_year_implausible"]
    [company] = fl.check_sequences(filings)
    assert [f["issues"] for f in filings] == [[], [], [], [], ["fiscal_year_implausible"]]
    assert [f["fiscal_label"] for f in filings] == ["FY2025Q1", "FY2025Q2", "FY2025Q3", "FY2025", None]
    assert (company["labelled_filings"], company["last_label"], company["duplicate_labels"]) == (4, "FY2025", [])
    # A third quarter tagged Q2 over its nine-month context, or tagged FY, claims neither of those labels.
    for tags, issues in ((("2025", "Q2"), ["context_length_mismatch"]),
                         (("2025", "FY"), ["form_period_mismatch", "context_length_mismatch"])):
        filings = calendar_year(2025, relabel={"Q3": tags})
        [company] = fl.check_sequences(filings)
        assert [f["issues"] for f in filings] == [[], [], issues, []]
        assert [f["fiscal_label"] for f in filings] == ["FY2025Q1", "FY2025Q2", None, "FY2025"]
        assert company["missing_labels"] == ["FY2025Q3"]
    # Nor does one whose year and period facts are left over from the second quarter's context.
    filings = calendar_year(2025)
    third = filing("10-Q", "2025-09-30", accession_number=filings[2]["accession_number"], filing_date="2025-09-30")
    filings[2] = third | fl.label_filing(third, cover(
        year=None, period=None, start="2025-01-01", end="2025-09-30", fiscal_year_end="--12-31") + [
        fact("DocumentFiscalYearFocus", "2025", start="2025-01-01", end="2025-06-30"),
        fact("DocumentFiscalPeriodFocus", "Q2", start="2025-01-01", end="2025-06-30")])
    fl.check_sequences(filings)
    assert [f["issues"] for f in filings] == [[], [], ["context_end_mismatch"], []]


def test_a_filing_held_for_another_reason_still_takes_part_in_the_company_comparison():
    # A wrong document type says nothing about the year or period, so that filing's label still counts
    # against the next quarter, which repeats it and is plausible on its own.
    rows = calendar_year(2025)
    other = filing("10-Q", "2026-03-31", accession_number=f"{WMT}-26-033100", filing_date="2026-03-31")
    other |= fl.label_filing(other, cover("2026", "Q1", start="2026-01-01", end="2026-03-31", document_type="10-K",
                                          fiscal_year_end="--12-31"))
    again = filing("10-Q", "2026-06-30", accession_number=f"{WMT}-26-063000", filing_date="2026-06-30")
    again |= fl.label_filing(again, cover("2026", "Q1", start="2026-04-01", end="2026-06-30",
                                          fiscal_year_end="--12-31"))
    assert (other["issues"], again["issues"]) == (["document_type_mismatch"], [])
    fl.check_sequences(rows + [other, again])
    assert all(f["status"] == "passed" for f in rows)
    assert other["issues"] == ["document_type_mismatch", "duplicate_fiscal_label"]
    assert (again["issues"], again["fiscal_label"]) == (["duplicate_fiscal_label"], None)


def test_gaps_are_reported_and_amendments_stay_out_of_the_sequence():
    filings = walmart_year(2026, skip=("Q2",))
    amendment = dict(filings[0], amendment_of_id="00000000-0000-0000-0000-000000000001", form="10-Q/A",
                     issues=list(filings[0]["issues"]))
    [company] = fl.check_sequences(filings + [amendment])
    assert company["missing_labels"] == ["FY2026Q2"]
    assert all(f["status"] == "passed" for f in filings + [amendment])


def test_served_label_prefers_the_selected_version_and_flags_disagreeing_versions():
    identity = filing()
    good = {"source_document_id": "a", "extraction_version": "facts-v1", "label": fl.label_filing(identity, cover())}
    other = {"source_document_id": "b", "extraction_version": "facts-v2",
             "label": fl.label_filing(identity, cover(year="2026"))}
    assert fl.served_label(identity, [good, other], ("a", "facts-v1"), True)["issues"] == []
    assert fl.served_label(identity, [good, other], None, True)["issues"] == ["no_fact_scope"]
    assert fl.served_label(identity, [good, other], None, False)["issues"] == ["fact_scope_conflict"]
    assert fl.served_label(identity, [good], None, False)["issues"] == []
    # The served copy has its own issue list: sequence checks do not reach the per-version evidence.
    served = fl.served_label(identity, [good], ("a", "facts-v1"), True)
    served["issues"].append("duplicate_fiscal_label")
    assert good["label"]["issues"] == []


def test_archive_mode_labels_the_bundled_microsoft_filing(tmp_path):
    output = tmp_path / "report"
    code = fl.main(["--config", str(PROJECT_ROOT / "config" / "shortlist.json"), "--ticker", "MSFT",
                    "--archive-root", str(PROJECT_ROOT), "--output", str(output)])
    assert code == 0
    report = json.loads((output / "fiscal-labels.json").read_text())
    # A checkout with a populated archive holds Microsoft's other filings too; the bundled one is always there.
    [msft] = [f for f in report["filings"] if f["accession_number"] == "0001193125-26-191507"]
    assert (msft["fiscal_label"], msft["status"]) == ("FY2026Q3", "passed")
    assert (msft["dei_period_end"], msft["dei_current_fiscal_year_end"]) == ("2026-03-31", "--06-30")
    summary = (output / "fiscal-labels.md").read_text()
    assert "| MSFT |" in summary and "every filing in scope has a label" in summary
    assert any(line.startswith("MSFT,0000789019,0001193125-26-191507")
               for line in (output / "fiscal-labels.csv").read_text().splitlines()[1:])
    assert not (output / "stored-dei-assertions.json").exists()


def test_cli_refuses_a_used_output_directory_and_unknown_tickers(tmp_path, capsys):
    (tmp_path / "old.txt").write_text("keep")
    args = ["--config", str(PROJECT_ROOT / "config" / "graphrag_priority.json"), "--archive-root", str(PROJECT_ROOT)]
    assert fl.main(args + ["--output", str(tmp_path)]) == 1
    assert fl.main(args + ["--ticker", "MSFT", "--output", str(tmp_path / "new")]) == 1
    assert "outside the config" in capsys.readouterr().err
    assert (tmp_path / "old.txt").read_text() == "keep" and not (tmp_path / "new").exists()


def test_priority_scope_names_the_six_graphrag_companies():
    scope = fl.load_scope(PROJECT_ROOT / "config" / "graphrag_priority.json")
    assert [c["ticker"] for c in scope["companies"]] == ["GOOGL", "AMZN", "WMT", "INTC", "CAH", "WDC"]
    assert (scope["since"], scope["until"], scope["forms"]) == ("2021-01-01", "2026-12-31", ["10-K", "10-Q"])


def test_every_issue_has_a_definition_and_sql_names_the_same_codes():
    sql = (PROJECT_ROOT / "src" / "sec_pipeline" / "migrations" / "019_fiscal_label_rules.sql").read_text()
    assert {code for code in fl.ISSUES if f"'{code}'" in sql} == set(fl.ISSUES) - {"fact_scope_conflict"}
    assert f"'{fl.LABEL_VERSION}'::text AS fiscal_label_version" in sql
    left_out = re.search(r"NOT i\.filing_issues && ARRAY\[(.*?)\]", sql, re.S)[1]
    assert set(re.findall(r"'([a-z_]+)'", left_out)) == fl.SELF_CONTRADICTED <= set(fl.ISSUES)
