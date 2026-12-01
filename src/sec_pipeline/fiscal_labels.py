"""Fiscal year and fiscal period of each 10-K and 10-Q, read from the filing's own DEI cover facts.

Every 10-K and 10-Q states on its cover which fiscal year and period it reports:
`dei:DocumentFiscalYearFocus` (`2026`) and `dei:DocumentFiscalPeriodFocus` (`FY`,
`Q1`, `Q2` or `Q3`). This module reads those two facts, with `dei:DocumentType`,
`dei:DocumentPeriodEndDate` and `dei:CurrentFiscalYearEndDate`, from the facts
stored in `sec.financial_facts` (or freshly extracted from an archived XBRL
instance), and gives each filing one label: fiscal_year 2026, fiscal_period Q1,
fiscal_label `FY2026Q1` (a 10-K is `FY2026`). A label is given only when nothing
contradicts it:

* Per filing: each fiscal fact is present once, undimensioned and well formed;
  the period fits the form (10-K FY, 10-Q Q1-Q3); DocumentType and
  DocumentPeriodEndDate agree with the SEC filing record, which must give a
  report date; the period fact's own context ends on that date and spans a
  quarter, the year to date or a year; a fiscal year of that name can end near
  that date; and the facts are the filer's.
* Per company: no two original filings claim one label, and labels advance with
  report dates (Q1 < Q2 < Q3 < FY < next Q1). A filing whose own facts
  contradict its year or period claims no label, so it is left out of this
  comparison and cannot withhold a neighbour's label.

The fiscal year is the filer's own: Walmart's FY2027Q1 ends on April 30, 2026,
and Intel's 53-week FY2022 ends on December 31, 2022. Nothing is derived from a
calendar, and no fact period changes.

Migrations 018 and 019 apply the same rules in `finance.filing_fiscal`, for the
fact version each filing serves. This module also audits every stored fact version,
reports company coverage gaps, and runs offline on archived filings.

    uv run --locked python -m sec_pipeline.fiscal_labels --config config/graphrag_priority.json \\
      --env-file .env --output outputs/fiscal-labels-20261130
    uv run --locked python -m sec_pipeline.fiscal_labels --config config/graphrag_priority.json \\
      --archive-root outputs/graphrag-20261130 --output outputs/fiscal-labels-archive-20261130
"""

from __future__ import annotations

import argparse
import calendar
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any
from uuid import UUID

from .dei_namespaces import DEI_NAMESPACE, is_dei_namespace
from .fact_coverage import CoverageError, _in_scope, _manifests, load_scope as _load_shortlist_scope

LABEL_VERSION = "fiscal-labels-v2"
YEAR, PERIOD, END, TYPE, FISCAL_YEAR_END = (
    "DocumentFiscalYearFocus", "DocumentFiscalPeriodFocus", "DocumentPeriodEndDate", "DocumentType",
    "CurrentFiscalYearEndDate")
DEI_FISCAL_CONCEPTS = (YEAR, PERIOD, END, TYPE, FISCAL_YEAR_END)
# The values of dei:fiscalPeriodItemType.
DEI_PERIODS = frozenset({"FY", "Q1", "Q2", "Q3", "Q4", "H1", "H2", "M9", "T1", "T2", "T3", "M8", "CY"})
FORM_PERIODS = {"10-K": ("FY",), "10-Q": ("Q1", "Q2", "Q3")}
PERIOD_RANK = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4, "FY": 4}
# Inclusive day counts of the DocumentFiscalPeriodFocus context: the quarter alone or
# the year to date, of 13 or 14 weeks or three months per quarter.
CONTEXT_DAYS = {"FY": ((350, 380),), "Q1": ((80, 100),), "Q2": ((80, 100), (170, 200)),
                "Q3": ((80, 100), (260, 290)), "Q4": ((80, 100), (350, 380))}
# PostgreSQL's \s, so that Python and the migrations trim values alike.
SPACE = " \t\n\r\f\v"

ISSUES = {
    "no_fact_scope": "The filing has no processed fact version to read.",
    "no_dei_facts": "The fact version holds none of the five DEI cover facts.",
    "fiscal_year_missing": "No undimensioned, non-nil dei:DocumentFiscalYearFocus.",
    "fiscal_year_conflict": "dei:DocumentFiscalYearFocus has more than one value.",
    "fiscal_year_invalid": "dei:DocumentFiscalYearFocus is not a four-digit year.",
    "fiscal_period_missing": "No undimensioned, non-nil dei:DocumentFiscalPeriodFocus.",
    "fiscal_period_conflict": "dei:DocumentFiscalPeriodFocus has more than one value.",
    "fiscal_period_invalid": "dei:DocumentFiscalPeriodFocus is not a DEI fiscal period code.",
    "document_type_missing": "No undimensioned, non-nil dei:DocumentType.",
    "document_type_conflict": "dei:DocumentType has more than one value.",
    "document_type_mismatch": "dei:DocumentType differs from the filing's form.",
    "period_end_missing": "No undimensioned, non-nil dei:DocumentPeriodEndDate.",
    "period_end_conflict": "dei:DocumentPeriodEndDate has more than one value.",
    "period_end_invalid": "dei:DocumentPeriodEndDate is not a YYYY-MM-DD date.",
    "report_date_missing": "The filing has no SEC report date to check dei:DocumentPeriodEndDate against.",
    "period_end_mismatch": "dei:DocumentPeriodEndDate differs from the filing's SEC report date.",
    "unsupported_form": "Only 10-K and 10-Q filings and their amendments receive labels.",
    "form_period_mismatch": "The fiscal period does not fit the form: a 10-K reports FY, a 10-Q Q1, Q2 or Q3.",
    "context_end_mismatch": "The fiscal period fact's context does not end on dei:DocumentPeriodEndDate.",
    "context_length_mismatch": "The fiscal period fact's context is not a quarter, the year to date or a year long.",
    "fiscal_year_implausible": "A fiscal year of this name cannot end near the report date.",
    "entity_mismatch": "The DEI facts name another CIK than the filing's.",
    "fact_scope_conflict": "The filing's stored fact versions give different labels.",
    "duplicate_fiscal_label": "Another original filing of the company has the same label.",
    "fiscal_sequence_out_of_order": "Labels do not advance with report dates at this filing.",
}
MISSING = frozenset({"no_fact_scope", "no_dei_facts", "fiscal_year_missing", "fiscal_period_missing"})
# The filing's own facts contradict its year or period, so it claims no label in the company comparison.
SELF_CONTRADICTED = frozenset({"form_period_mismatch", "context_end_mismatch", "context_length_mismatch",
                               "fiscal_year_implausible"})
STATUSES = ("passed", "review_required", "missing")


class FiscalLabelError(ValueError):
    """The scope, inputs, or output location cannot be used."""


# --------------------------------------------------------------------- facts owner

def _get(fact: Any, name: str) -> Any:
    return fact.get(name) if isinstance(fact, Mapping) else getattr(fact, name, None)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, date) else str(value)


def _date(text: str | None) -> date | None:
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def dei_assertions(facts: Iterable[Any]) -> list[dict[str, Any]]:
    """Every DEI cover fact the labels read, with its locator.

    Accepts stored rows (mappings with the `sec.financial_facts` columns) or
    `FactInput` records. `qualified` marks the facts that count: undimensioned,
    not nil, and with a value. The others stay in the evidence.
    """
    found = []
    for fact in facts:
        name, namespace = _get(fact, "concept_name"), _get(fact, "concept_namespace")
        if name not in DEI_FISCAL_CONCEPTS or not is_dei_namespace(namespace):
            continue
        reference = _get(fact, "source_reference") or {}
        dimensions = _get(fact, "dimensions") or []
        raw = _get(fact, "raw_value")
        nil = bool(_get(fact, "is_nil"))
        start, kind = _get(fact, "period_start"), _get(fact, "period_kind")
        end = _get(fact, "period_end") if kind == "duration" else _get(fact, "instant_date")
        found.append({
            "fact_id": _iso(_get(fact, "id")), "occurrence_key": _get(fact, "occurrence_key"),
            "concept_namespace": namespace, "concept_name": name, "raw_value": raw,
            "value": raw.strip(SPACE) if isinstance(raw, str) else None, "is_nil": nil,
            "dimension_count": len(dimensions), "period_kind": kind, "period_start": _iso(start),
            "context_end": _iso(end), "context_ref": reference.get("context_ref"), "xpath": reference.get("xpath"),
            "entity_identifier": (reference.get("entity") or {}).get("identifier"),
            "qualified": not nil and not dimensions and isinstance(raw, str),
        })
    return sorted(found, key=lambda a: (DEI_FISCAL_CONCEPTS.index(a["concept_name"]), a["occurrence_key"] or ""))


# --------------------------------------------------------------------- integration

def fiscal_label(year: int, period: str) -> str:
    """`FY2026` for a fiscal year, `FY2026Q1` for a quarter of it."""
    return f"FY{year}" if period == "FY" else f"FY{year}{period}"


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def plausible_fiscal_year(year: int, period: str, period_end: date) -> bool:
    """Whether a fiscal year named `year` can contain a `period` ending on `period_end`.

    The year end is estimated three months per remaining quarter ahead, less 15 days
    so that a 52/53-week year closing in early January keeps the prior year's
    name. Filers name the year for the calendar year in which it ends, or, when it
    ends from January to March, sometimes for the year in which it began.
    """
    anchor = _add_months(period_end, 3 * (4 - PERIOD_RANK[period])) - timedelta(days=15)
    offset = anchor.year - year
    return offset == 0 or (offset == 1 and anchor.month <= 3)


def _context_fits(assertion: dict[str, Any], ranges: tuple[tuple[int, int], ...]) -> bool:
    start, end = _date(assertion["period_start"]), _date(assertion["context_end"])
    if assertion["period_kind"] != "duration" or start is None or end is None:
        return False
    days = (end - start).days + 1
    return any(low <= days <= high for low, high in ranges)


def _finish(result: dict[str, Any]) -> dict[str, Any]:
    issues = result["issues"]
    result["status"] = "missing" if MISSING & set(issues) else "review_required" if issues else "passed"
    passed = result["status"] == "passed"
    result["fiscal_year"] = result["dei_fiscal_year"] if passed else None
    result["fiscal_period"] = result["dei_fiscal_period"] if passed else None
    result["fiscal_label"] = fiscal_label(result["dei_fiscal_year"], result["dei_fiscal_period"]) if passed else None
    return result


def label_filing(filing: Mapping[str, Any], facts: Iterable[Any] | None) -> dict[str, Any]:
    """The fiscal label of one filing from one fact version, with the reasons it is withheld.

    `filing` supplies `cik`, `form` and the SEC `reporting_period_end`. `facts` are
    that version's stored or extracted facts, or None when the filing has no
    processed fact version. Issues follow the order of `finance.filing_fiscal`.
    """
    assertions = [] if facts is None else dei_assertions(facts)
    issues: list[str] = []
    if facts is None:
        issues.append("no_fact_scope")
    elif not assertions:
        issues.append("no_dei_facts")
    values = {name: sorted({a["value"] for a in assertions if a["qualified"] and a["concept_name"] == name})
              for name in DEI_FISCAL_CONCEPTS}

    def single(name: str, code: str, valid) -> tuple[str | None, Any]:
        found = values[name]
        if len(found) == 1:
            parsed = valid(found[0])
            if parsed is None:
                issues.append(f"{code}_invalid")
            return found[0], parsed
        if assertions and not found:
            issues.append(f"{code}_missing")
        elif len(found) > 1:
            issues.append(f"{code}_conflict")
        return None, None

    _, year = single(YEAR, "fiscal_year", lambda v: int(v) if re.fullmatch(r"[0-9]{4}", v) else None)
    _, period = single(PERIOD, "fiscal_period", lambda v: v if v in DEI_PERIODS else None)
    form = str(filing.get("form") or "")
    base_form = form[:-2] if form.endswith("/A") else form
    document_type, _ = single(TYPE, "document_type", lambda v: v)
    if document_type is not None and document_type not in {form, base_form}:
        issues.append("document_type_mismatch")
    _, period_end = single(END, "period_end", _date)
    reported_end = _date(_iso(filing.get("reporting_period_end")))
    if reported_end is None:
        issues.append("report_date_missing")
    elif period_end and period_end != reported_end:
        issues.append("period_end_mismatch")
    if base_form not in FORM_PERIODS:
        issues.append("unsupported_form")
    elif period is not None and period not in FORM_PERIODS[base_form]:
        issues.append("form_period_mismatch")
    period_facts = [a for a in assertions if a["qualified"] and a["concept_name"] == PERIOD]
    if period_end and any(_date(a["context_end"]) != period_end for a in period_facts):
        issues.append("context_end_mismatch")
    if period in CONTEXT_DAYS and any(not _context_fits(a, CONTEXT_DAYS[period]) for a in period_facts):
        issues.append("context_length_mismatch")
    anchor = period_end or reported_end
    if year is not None and period in PERIOD_RANK and anchor and not plausible_fiscal_year(year, period, anchor):
        issues.append("fiscal_year_implausible")
    cik = str(filing.get("cik") or "").lstrip("0")
    if cik and any(a["entity_identifier"] and a["entity_identifier"].lstrip("0") != cik
                   for a in assertions if a["qualified"]):
        issues.append("entity_mismatch")
    fiscal_year_ends = values[FISCAL_YEAR_END]
    return _finish({
        "dei_fiscal_year": year, "dei_fiscal_period": period, "dei_document_type": document_type,
        "dei_period_end": _iso(period_end),
        "dei_current_fiscal_year_end": fiscal_year_ends[0] if len(fiscal_year_ends) == 1 else None,
        "issues": issues, "assertions": assertions,
    })


def _sequence_rank(filing: Mapping[str, Any]) -> int | None:
    if (filing.get("amendment_of_id") is None and filing.get("form") in FORM_PERIODS
            and filing.get("dei_fiscal_year") is not None and filing.get("dei_fiscal_period") in PERIOD_RANK
            and not SELF_CONTRADICTED & set(filing.get("issues") or ())):
        return filing["dei_fiscal_year"] * 10 + PERIOD_RANK[filing["dei_fiscal_period"]]
    return None


def _rank_label(rank: int) -> str:
    year, step = divmod(rank, 10)
    return fiscal_label(year, "FY" if step == 4 else f"Q{step}")


def check_sequences(filings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare each company's original 10-K/10-Q labels; return one finding per company.

    Adds `duplicate_fiscal_label` and `fiscal_sequence_out_of_order` to the filings
    concerned and withholds their labels. Order is by DEI report date (else the SEC
    report date), filing date and accession, as in `finance.filing_fiscal`. A filing
    with a `SELF_CONTRADICTED` issue is left out: its own facts already refute its
    year or period, so its label is withheld without touching its neighbours.
    `missing_labels` lists quarters and years between a company's first and last
    label that no filing in the input claims: an acquisition or loading gap, or a
    mislabelled neighbour. Filings marked `in_scope: False` take part in the
    comparison but not in the findings.
    """
    companies: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for filing in filings:
        if _sequence_rank(filing) is not None:
            companies[str(filing["cik"])].append(filing)
    findings = []
    for cik, rows in sorted(companies.items()):
        rows.sort(key=lambda f: (f.get("dei_period_end") or _iso(f.get("reporting_period_end")) or "",
                                 _iso(f.get("filing_date")) or "", f.get("accession_number") or ""))
        ranks = [_sequence_rank(f) for f in rows]
        counts = Counter(ranks)
        for index, (filing, rank) in enumerate(zip(rows, ranks)):
            if counts[rank] > 1:
                filing["issues"].append("duplicate_fiscal_label")
            if (index and ranks[index - 1] > rank) or (index + 1 < len(rows) and ranks[index + 1] < rank):
                filing["issues"].append("fiscal_sequence_out_of_order")
        scoped = [rank for filing, rank in zip(rows, ranks) if filing.get("in_scope", True)]
        if not scoped:
            continue
        claimed = set(scoped)
        expected = [year * 10 + step for year in range(min(scoped) // 10, max(scoped) // 10 + 1)
                    for step in (1, 2, 3, 4) if min(scoped) <= year * 10 + step <= max(scoped)]
        findings.append({
            "cik": cik, "ticker": rows[0].get("ticker"), "labelled_filings": len(scoped),
            "first_label": _rank_label(min(scoped)), "last_label": _rank_label(max(scoped)),
            "missing_labels": [_rank_label(rank) for rank in expected if rank not in claimed],
            "duplicate_labels": sorted({_rank_label(rank) for rank in scoped if counts[rank] > 1}),
        })
    for filing in filings:
        _finish(filing)
    return findings


def served_label(filing: Mapping[str, Any], versions: list[dict[str, Any]],
                 selected: tuple[str, str] | None, selection_known: bool) -> dict[str, Any]:
    """The label a filing serves, given the label of each of its stored fact versions.

    With `finance.filing` available (`selection_known`), the served version is the
    one it selects, as in `finance.filing_fiscal`. Before migration 010, a single
    version is used; several are used only when their labels and issues agree.
    """
    if selection_known:
        chosen = next((v for v in versions if (v["source_document_id"], v["extraction_version"]) == selected), None)
    else:
        chosen = versions[0] if versions else None
    if chosen is None:
        return label_filing(filing, None)
    result = chosen["label"] | {"issues": list(chosen["label"]["issues"])}
    outcomes = {(v["label"]["dei_fiscal_year"], v["label"]["dei_fiscal_period"], tuple(v["label"]["issues"]))
                for v in versions}
    if not selection_known and len(outcomes) > 1:
        result["issues"].append("fact_scope_conflict")
    return result


# ----------------------------------------------------------------------- readers

# Every filing of the companies is read, as finance.filing_fiscal compares them all;
# only those filed in the scope's window are reported.
FILINGS_SQL = """
SELECT f.id AS filing_id, c.cik, c.ticker AS stored_ticker, c.name AS company_name, f.accession_number,
       f.form, f.filing_date, f.reporting_period_end, f.amendment_of_id,
       f.filing_date BETWEEN %(since)s AND %(until)s AS in_scope
FROM sec.filings f JOIN sec.companies c ON c.id = f.company_id
WHERE c.cik = ANY(%(ciks)s) AND f.form = ANY(%(forms)s)
ORDER BY c.cik, f.filing_date, f.accession_number"""

DEI_FACTS_SQL = """
SELECT ff.id, ff.filing_id, ff.source_document_id, ff.extraction_version, ff.occurrence_key,
       ff.concept_namespace, ff.concept_name, ff.raw_value, ff.is_nil, ff.dimensions, ff.period_kind,
       ff.period_start, ff.period_end, ff.instant_date, ff.source_reference
FROM sec.financial_facts ff
WHERE ff.filing_id = ANY(%(filing_ids)s) AND ff.concept_name = ANY(%(names)s) AND ff.concept_namespace ~ %(dei)s
ORDER BY ff.filing_id, ff.source_document_id, ff.extraction_version, ff.occurrence_key"""

VERSIONS_SQL = """
SELECT filing_id, processing_family, processing_set_id, fact_source_document_id, fact_extraction_version
FROM finance.filing_version
WHERE filing_id = ANY(%(filing_ids)s) AND fact_source_document_id IS NOT NULL"""

SELECTED_SQL = """
SELECT filing_id, processing_family, processing_set_id, fact_source_document_id, fact_extraction_version
FROM finance.filing WHERE filing_id = ANY(%(filing_ids)s)"""

SOURCES_SQL = """
SELECT id, filing_id, role, source_url, sha256 FROM sec.source_documents WHERE id = ANY(%(ids)s)"""


def load_scope(path: Path) -> dict[str, Any]:
    """A shortlist-style scope (`config/shortlist.json` format): since, until, forms, companies."""
    try:
        return _load_shortlist_scope(path)
    except CoverageError as exc:
        raise FiscalLabelError(str(exc)) from exc


def _rows(conn, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    cursor = conn.execute(query, params)
    names = [column.name for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def read_database(conn, scope: dict[str, Any]) -> dict[str, Any]:
    """Read the scope's filings and DEI facts from `sec.financial_facts` and label them.

    Read-only: run it in a read-only, repeatable-read transaction. Returns the
    filings (each with its served label and the label of every stored fact
    version) and the stored DEI facts grouped by fact version.
    """
    tickers = {c["cik"]: c["ticker"] for c in scope["companies"]}
    filings = _rows(conn, FILINGS_SQL, {"ciks": list(tickers), "forms": scope["forms"],
                                        "since": scope["since"], "until": scope["until"]})
    ids = [f["filing_id"] for f in filings]
    facts = _rows(conn, DEI_FACTS_SQL, {"filing_ids": ids, "names": list(DEI_FISCAL_CONCEPTS),
                                        "dei": "^" + DEI_NAMESPACE + "$"})
    finance = conn.execute("SELECT to_regclass('finance.filing')").fetchone()[0] is not None
    versions = _rows(conn, VERSIONS_SQL, {"filing_ids": ids}) if finance else []
    selected = {row["filing_id"]: row for row in _rows(conn, SELECTED_SQL, {"filing_ids": ids})} if finance else {}

    scopes: dict[Any, dict[tuple[Any, str], dict[str, Any]]] = defaultdict(dict)
    for fact in facts:
        key = (fact["source_document_id"], fact["extraction_version"])
        scopes[fact["filing_id"]].setdefault(key, {"facts": [], "processing_sets": []})["facts"].append(fact)
    for row in versions:
        key = (row["fact_source_document_id"], row["fact_extraction_version"])
        scopes[row["filing_id"]].setdefault(key, {"facts": [], "processing_sets": []})["processing_sets"].append(
            {"processing_family": row["processing_family"], "processing_set_id": str(row["processing_set_id"])})
    source_ids = sorted({key[0] for found in scopes.values() for key in found}, key=str)
    sources = {row["id"]: row for row in _rows(conn, SOURCES_SQL, {"ids": source_ids})} if source_ids else {}

    results, stored = [], []
    for filing in filings:
        identity = {
            "ticker": tickers[filing["cik"]], "cik": filing["cik"], "stored_ticker": filing["stored_ticker"],
            "company_name": filing["company_name"], "filing_id": str(filing["filing_id"]),
            "accession_number": filing["accession_number"], "form": filing["form"],
            "filing_date": _iso(filing["filing_date"]), "reporting_period_end": _iso(filing["reporting_period_end"]),
            "amendment_of_id": _iso(filing["amendment_of_id"]), "in_scope": filing["in_scope"],
        }
        choice = selected.get(filing["filing_id"]) or {}
        served_key = ((choice.get("fact_source_document_id"), choice.get("fact_extraction_version"))
                      if choice.get("fact_source_document_id") else None)
        labelled = []
        for (source_id, version), found in sorted(scopes.get(filing["filing_id"], {}).items(), key=lambda i: str(i[0])):
            source = sources.get(source_id) or {}
            is_served = (source_id, version) == served_key
            labelled.append({"source_document_id": source_id, "extraction_version": version,
                             "source_role": source.get("role"), "source_url": source.get("source_url"),
                             "source_sha256": source.get("sha256"), "processing_sets": found["processing_sets"],
                             "served": is_served, "label": label_filing(identity, found["facts"])})
            if not filing["in_scope"]:
                continue
            # One record per stored fact version, in the shape the GraphRAG fiscal QA reads as --dei.
            stored.append({
                "accession": filing["accession_number"], "filing_id": str(filing["filing_id"]),
                "selection": {"served": is_served,
                              "processing_family": choice.get("processing_family") if is_served else None,
                              "processing_set_id": _iso(choice.get("processing_set_id")) if is_served else None,
                              "processing_sets": found["processing_sets"]},
                "source": {"id": str(source_id), "extraction_version": version, "role": source.get("role"),
                           "source_url": source.get("source_url"), "sha256": source.get("sha256")},
                "facts": [_jsonable(fact) for fact in found["facts"]],
            })
        served = served_label(identity, labelled, served_key, finance)
        for version in labelled:
            version["source_document_id"] = str(version["source_document_id"])
            version["label"] = _brief(version["label"])
        results.append(identity | {
            "served_processing_family": choice.get("processing_family"),
            "served_processing_set_id": _iso(choice.get("processing_set_id")),
            "served_source_document_id": _iso(served_key[0]) if served_key else None,
            "served_extraction_version": served_key[1] if served_key else None,
            "fact_versions": labelled,
        } | served)
    return {"filings": results, "stored_dei": stored, "selection": "finance.filing" if finance else "single_version"}


def read_archives(scope: dict[str, Any], roots: Iterable[Path]) -> dict[str, Any]:
    """Label the verified archives in scope offline, from freshly extracted facts."""
    from .fact_extraction import XML_ROLE, FactExtractionError, extract_facts
    from .filing_sources import verify_filing

    tickers = {c["cik"]: c["ticker"] for c in scope["companies"]}
    results: dict[str, dict[str, Any]] = {}
    for root in (Path(r).resolve() for r in roots):
        manifests = _manifests(root)
        if not manifests:
            raise FiscalLabelError(f"No source manifests found in archive root: {root}")
        for path in manifests:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not _in_scope(raw, scope) or raw["accession_number"] in results:
                continue
            identity = {"ticker": tickers[raw["cik"]], "cik": raw["cik"], "filing_id": None,
                        "accession_number": raw["accession_number"], "form": raw["form"],
                        "filing_date": raw["filing_date"], "reporting_period_end": raw.get("reporting_period_end"),
                        "amendment_of_id": None}
            try:
                manifest = verify_filing(path, root)
                [xml] = [record for record in manifest["files"] if record["role"] == XML_ROLE]
                extraction = extract_facts(root / xml["local_path"], filing_id=UUID(int=0),
                                           source_document_id=UUID(int=0))
            except (OSError, ValueError, KeyError, TypeError, FactExtractionError) as exc:
                results[raw["accession_number"]] = identity | _finish({
                    "dei_fiscal_year": None, "dei_fiscal_period": None, "dei_document_type": None,
                    "dei_period_end": None, "dei_current_fiscal_year_end": None, "issues": ["no_fact_scope"],
                    "assertions": [], "archive_error": str(exc)[:200]})
                continue
            results[raw["accession_number"]] = identity | {"xml_sha256": xml["sha256"]} | label_filing(
                identity, extraction.facts)
    return {"filings": sorted(results.values(), key=lambda r: (r["ticker"], r["filing_date"], r["accession_number"])),
            "stored_dei": None, "selection": "archive"}


def _brief(label: dict[str, Any]) -> dict[str, Any]:
    return {key: label[key] for key in ("dei_fiscal_year", "dei_fiscal_period", "fiscal_label", "status", "issues")}


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (date, UUID)):
        return str(value) if isinstance(value, UUID) else value.isoformat()
    return value


# ----------------------------------------------------------------------- report

def build_report(scope: dict[str, Any], collected: dict[str, Any], *, source: str) -> dict[str, Any]:
    companies = check_sequences(collected["filings"])
    filings = [f for f in collected["filings"] if f.get("in_scope", True)]
    by_cik = {c["cik"]: c for c in companies}
    rollup = []
    for company in scope["companies"]:
        mine = [f for f in filings if f["cik"] == company["cik"]]
        statuses = Counter(f["status"] for f in mine)
        sequence = by_cik.get(company["cik"], {})
        rollup.append({"ticker": company["ticker"], "cik": company["cik"], "filings": len(mine),
                       **{status: statuses.get(status, 0) for status in STATUSES},
                       "first_label": sequence.get("first_label"), "last_label": sequence.get("last_label"),
                       "missing_labels": sequence.get("missing_labels", []),
                       "duplicate_labels": sequence.get("duplicate_labels", [])})
    statuses = Counter(f["status"] for f in filings)
    attention = (not filings or any(f["status"] != "passed" for f in filings)
                 or any(c["missing_labels"] or not c["filings"] for c in rollup))
    return {
        "label_version": LABEL_VERSION, "ran_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source, "selection": collected["selection"],
        "scope": {key: scope[key] for key in ("since", "until", "forms")} | {"companies": scope["companies"]},
        "status": "review_required" if attention else "passed",
        "totals": {"filings": len(filings), **{status: statuses.get(status, 0) for status in STATUSES}},
        "issues": dict(sorted(Counter(issue for f in filings for issue in f["issues"]).items())),
        "companies": rollup, "filings": filings, "issue_definitions": ISSUES,
    }


CSV_FIELDS = ("ticker", "cik", "accession_number", "form", "filing_date", "reporting_period_end",
              "fiscal_label", "fiscal_year", "fiscal_period", "status", "issues", "dei_fiscal_year",
              "dei_fiscal_period", "dei_document_type", "dei_period_end", "dei_current_fiscal_year_end",
              "filing_id", "served_processing_family", "served_processing_set_id", "served_source_document_id",
              "served_extraction_version", "fact_versions", "fact_versions_disagreeing")


def _csv_row(filing: dict[str, Any]) -> dict[str, Any]:
    versions = filing.get("fact_versions") or []
    labels = {(v["label"]["dei_fiscal_year"], v["label"]["dei_fiscal_period"]) for v in versions}
    return {field: filing.get(field) for field in CSV_FIELDS} | {
        "issues": ";".join(filing["issues"]), "fact_versions": len(versions),
        "fact_versions_disagreeing": len(labels) > 1}


def render_markdown(report: dict[str, Any]) -> str:
    totals = report["totals"]
    lines = [
        f"# Fiscal labels from DEI ({report['label_version']})", "",
        f"Source: {report['source']} (served version: {report['selection']}). "
        f"Scope: {', '.join(c['ticker'] for c in report['scope']['companies'])}; "
        f"{'/'.join(report['scope']['forms'])} filed {report['scope']['since']} to {report['scope']['until']}. "
        f"Run {report['ran_at_utc']}.", "",
        f"**{totals['filings']} filings: {totals['passed']} passed, {totals['review_required']} review required, "
        f"{totals['missing']} missing.** Overall: `{report['status']}`.", "",
        "| Ticker | Filings | Passed | Review | Missing | First label | Last label | Gaps in labels |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for c in report["companies"]:
        lines.append(f"| {c['ticker']} | {c['filings']} | {c['passed']} | {c['review_required']} | {c['missing']} | "
                     f"{c['first_label'] or ''} | {c['last_label'] or ''} | {', '.join(c['missing_labels']) or 'none'} |")
    held = [f for f in report["filings"] if f["status"] != "passed"]
    lines += ["", "## Filings without a label", ""]
    if held:
        lines += ["| Ticker | Form | Accession | Report date | DEI year | DEI period | Issues |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {f['ticker']} | {f['form']} | {f['accession_number']} | {f.get('reporting_period_end') or ''} | "
                  f"{f['dei_fiscal_year'] or ''} | {f['dei_fiscal_period'] or ''} | {', '.join(f['issues'])} |"
                  for f in held]
    else:
        lines.append("None: every filing in scope has a label.")
    if report["issues"]:
        lines += ["", "## Issues", "", "| Issue | Filings | Meaning |", "| --- | ---: | --- |"]
        lines += [f"| `{code}` | {count} | {ISSUES[code]} |" for code, count in report["issues"].items()]
    return "\n".join(lines) + "\n"


def write_outputs(report: dict[str, Any], stored_dei: list[dict[str, Any]] | None, output: Path) -> list[Path]:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FiscalLabelError(f"Output directory must be new or empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    written = [output / "fiscal-labels.json", output / "fiscal-labels.csv", output / "fiscal-labels.md"]
    written[0].write_text(json.dumps(_jsonable(report), indent=1, sort_keys=False) + "\n", encoding="utf-8")
    with written[1].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(_csv_row(f) for f in report["filings"])
    written[2].write_text(render_markdown(report), encoding="utf-8")
    if stored_dei is not None:
        written.append(output / "stored-dei-assertions.json")
        written[-1].write_text(json.dumps(stored_dei, indent=1) + "\n", encoding="utf-8")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, required=True, help="Shortlist-style scope, e.g. config/graphrag_priority.json")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--env-file", type=Path, help="Read stored facts from the database this file selects.")
    source.add_argument("--archive-root", type=Path, action="append", help="Read verified archives (repeatable).")
    parser.add_argument("--ticker", action="append", help="Limit to these configured tickers (repeatable).")
    parser.add_argument("--output", type=Path, required=True, help="New or empty directory for the report.")
    args = parser.parse_args(argv)
    try:
        scope = load_scope(args.config)
        if args.ticker:
            unknown = set(args.ticker) - {c["ticker"] for c in scope["companies"]}
            if unknown:
                raise FiscalLabelError(f"Tickers outside the config: {', '.join(sorted(unknown))}")
            scope["companies"] = [c for c in scope["companies"] if c["ticker"] in args.ticker]
        if args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
            raise FiscalLabelError(f"Output directory must be new or empty: {args.output}")
        if args.env_file:
            import psycopg
            from .database import connect
            with connect(args.env_file) as conn:
                conn.read_only = True
                conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
                collected = read_database(conn, scope)
                conn.rollback()
            source_name = "database (sec.financial_facts)"
        else:
            collected = read_archives(scope, args.archive_root)
            source_name = "verified archives (facts-v1 extraction)"
        report = build_report(scope, collected, source=source_name)
        written = write_outputs(report, collected["stored_dei"], args.output)
    except (FiscalLabelError, CoverageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"status": report["status"], "totals": report["totals"], "issues": report["issues"],
                      "outputs": [str(path) for path in written]}, indent=1))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
