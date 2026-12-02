"""The table and fiscal QA scripts read their JSON inputs as UTF-8, whatever the platform's default encoding."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from sec_pipeline.table_sections import canonical
from tests.test_fiscal_calendar_validation import dei_scope, filing  # noqa: F401 (fixtures)
from tests.test_fiscal_table_qa import captures, snapshot  # noqa: F401 (fixtures)
from tests.test_historical_table_validation import ACCESSION, MISSING, SET, inventory
from tests.test_table_relations import relationship_snapshot
from tests.test_v4_table_cells import conflict_fixture

REPOSITORY = Path(__file__).resolve().parents[1]
# The closing quotation mark is the bytes E2 80 9D in UTF-8. Windows-1252 has no character at 9D and ASCII none
# above 7F, so a read that falls back to either default fails on this name.
NAME = "Société “Générale”"
# With and without the byte-order mark that Windows PowerShell 5.1 writes for -Encoding utf8.
ENCODINGS = pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"], ids=["plain", "byte-order-mark"])


def run_script(name, *arguments):
    """Run a script with the default text encoding forced away from UTF-8.

    Windows then uses its ANSI code page, and other systems use ASCII under the C locale.
    """
    env = os.environ | {"PYTHONPATH": str(REPOSITORY / "src"), "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0",
                        "LC_ALL": "C"}
    return subprocess.run([sys.executable, str(REPOSITORY / "scripts" / name), *map(str, arguments)],
                          cwd=REPOSITORY, env=env, capture_output=True, text=True)


def write(path, value, encoding):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding=encoding)
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@ENCODINGS
def test_output_check_reads_utf8_inputs(snapshot, tmp_path, encoding):  # noqa: F811
    snapshot["tables"][0]["title"] = NAME
    labels = {"filing_id": "filing", "fiscal_year": 2025, "fiscal_period": "FY"}
    scoped = labels | {"processing_set_id": "set", "processing_family": "legacy"}
    exports = {"filings": [labels | {"company_name": NAME}], "tables": [scoped | {"id": "table"}],
               "cells": [scoped | {"id": "cell", "table_id": "table"}]}
    run = run_script("check_fiscal_table_outputs.py",
                     "--snapshot", write(tmp_path / "snapshot.json", snapshot, encoding),
                     "--downstream", write(tmp_path / "downstream.json", exports, encoding),
                     "--verified-dei", write(tmp_path / "dei.json", scoped | {"verified_dei": True, "evidence": NAME},
                                             encoding),
                     "--output", tmp_path / "result.json")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["passed", "matched_verified_dei"]
    assert read(tmp_path / "result.json") == {"consistency": "passed", "correctness": "matched_verified_dei",
                                              "issues": []}


@ENCODINGS
def test_lineage_check_reads_utf8_inputs(snapshot, captures, tmp_path, encoding):  # noqa: F811
    snapshot["tables"][0]["structure"]["caption"] = NAME
    before, after = (capture | {"operator": NAME} for capture in captures)
    run = run_script("check_fiscal_table_lineage.py",
                     "--before", write(tmp_path / "before.json", snapshot, encoding),
                     "--after", write(tmp_path / "after.json", deepcopy(snapshot), encoding),
                     "--before-capture", write(tmp_path / "before-capture.json", before, encoding),
                     "--after-capture", write(tmp_path / "after-capture.json", after, encoding),
                     "--output", tmp_path / "result.json")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["lineage_unchanged"]
    assert read(tmp_path / "result.json")["relations"]["tables"]["updated"] == []


@ENCODINGS
def test_fiscal_label_check_reads_utf8_inputs_and_snapshots(filing, dei_scope, tmp_path, encoding):  # noqa: F811
    set_id = "cb9527af-9730-42d6-9249-3dd992f64011"
    selection = {"contract": "legacy", "id": set_id}
    receiving = {"identity": {"origin": NAME}, "filings": [
        filing | {"id": filing["filing_id"], "cik": filing["CIK"], "accession_number": filing["accession"]}]}
    dei_scope["source"]["label"] = NAME
    official = {"filing_id": "filing", "fiscal_year": "2026", "fiscal_period": "Q1"}
    row = official | {"processing_family": "legacy", "processing_set_id": set_id}
    release = {"accession": filing["accession"], "selection": selection, "evidence": NAME,
               "exports": {"filings": [official], "tables": [row | {"id": "t"}],
                           "cells": [row | {"id": "c", "table_id": "t"}]}}
    write(tmp_path / "snapshots" / filing["accession"] / f"legacy--{set_id}" / "snapshot.json", {
        "accession": filing["accession"], "filing": {"id": "filing", "company_name": NAME}, "selection": selection,
        "selected_processing_set": {"id": set_id, "filing_id": "filing"},
        "tables": [{"id": "t"}], "table_cells": [{"id": "c", "table_id": "t"}]}, encoding)
    out = tmp_path / "out"
    run = run_script("validate_fiscal_labels.py",
                     "--calendar", REPOSITORY / "config/graphrag_fiscal_calendars.json",
                     "--inventory", write(tmp_path / "inventory.json", receiving, encoding),
                     "--dei", write(tmp_path / "dei.json", [dei_scope | {"accession": filing["accession"]}], encoding),
                     "--published", write(tmp_path / "published.json", [release], encoding),
                     "--snapshots", tmp_path / "snapshots",
                     "--live-catalog", write(tmp_path / "catalog.json", {"database": NAME}, encoding),
                     "--output", out)
    assert run.returncode == 0, run.stderr
    receipt = read(out / "fiscal-label-run.json")
    assert receipt["input_inventory_identity"] == {"origin": NAME}
    assert receipt["live_catalog"] == {"database": NAME}
    evidence, = read(out / "fiscal-label-evidence.json")
    assert evidence["publication"]["exports"][0]["publication_evidence"] == NAME
    assert (evidence["calculated_vs_dei"], evidence["calculated_vs_published"]) == ("match", "match")
    assert (evidence["publication"]["table_inheritance"], evidence["publication"]["cell_inheritance"]) == (
        "passed", "passed")


@ENCODINGS
def test_table_replay_reads_utf8_inventory_snapshot_and_manifest(tmp_path, encoding):
    replay, out = tmp_path / "replay", tmp_path / "out"
    stored = inventory()
    stored["filings"][0]["company_name"] = NAME
    table, fact, _ = conflict_fixture(issue=False)
    saved = canonical(relationship_snapshot(table, [fact]))
    saved.update(accession=ACCESSION, selection={"contract": "legacy", "id": SET}, chunks=[])
    saved["filing"]["company_name"] = NAME
    write(replay / "shared-inventory.json", stored, encoding)
    write(replay / ACCESSION / f"legacy--{SET}" / "snapshot.json", saved, encoding)
    acquired = write(tmp_path / "acquired.json", [
        {"ticker": "AAPL", "accession_number": MISSING, "form": "10-Q", "company_name": NAME}], encoding)
    run = run_script("validate_historical_tables.py", "--replay", replay, "--output", out, "--ticker", "AAPL",
                     "--manifest", acquired)
    assert "Traceback" not in run.stderr, run.stderr
    assert read(out / "shared-inventory.json")["filings"][0]["company_name"] == NAME
    # The runner keeps a snapshot only once it has read it. This synthetic one has no source receipts, so its
    # audit stays incomplete; the read is what this test covers.
    assert read(out / ACCESSION / f"legacy--{SET}" / "snapshot.json") == saved
    manifest = read(out / "candidate_manifest.json")
    assert manifest["manifest_paths"] == [str(acquired)]
    assert {row["accession"] for row in manifest["filings"]} == {ACCESSION, MISSING}
