"""Tests for the import pipeline."""

from __future__ import annotations

from pathlib import Path

from ledger_mcp.config import Settings
from ledger_mcp.db import Database, create_database
from ledger_mcp.ingest import import_file

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_import_csv_file(database: Database) -> None:
    summary = import_file(EXAMPLES / "sample_ledger.csv", database=database)
    assert summary.transactions_imported == 16
    assert summary.accounts_created == 7
    assert summary.parser == "csv"
    assert summary.reconciled is True


def test_import_xlsx_file(database: Database) -> None:
    summary = import_file(EXAMPLES / "resident_ledger.xlsx", database=database)
    assert summary.transactions_imported == 16
    assert summary.parser == "resident-xlsx"


def test_reimport_is_idempotent(tmp_path: Path) -> None:
    database = create_database(Settings.from_env(db_path=tmp_path / "l.db"))
    first = import_file(EXAMPLES / "sample_ledger.csv", database=database)
    second = import_file(EXAMPLES / "sample_ledger.csv", database=database)
    assert first.transactions_imported == 16
    assert second.transactions_imported == 0
    assert any("already imported" in w for w in second.warnings)


def test_force_parser(database: Database) -> None:
    summary = import_file(EXAMPLES / "sample_ledger.csv", database=database, parser_name="csv")
    assert summary.transactions_imported == 16
