"""Tests for the Typer CLI."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from ledger_mcp.cli import app

runner = CliRunner()
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "ledger-mcp" in result.stdout


def test_import_and_inspect(tmp_path: Path) -> None:
    db = str(tmp_path / "cli.db")
    result = runner.invoke(app, ["import", str(EXAMPLES / "sample_ledger.csv"), "--db", db])
    assert result.exit_code == 0
    assert "Imported 16 transactions" in result.stdout
    assert "matches source" in result.stdout

    accounts = runner.invoke(app, ["accounts", "--db", db])
    assert accounts.exit_code == 0
    assert "Rent" in accounts.stdout

    balance = runner.invoke(app, ["balance", "--db", db])
    assert balance.exit_code == 0
    assert "$0.00" in balance.stdout

    income = runner.invoke(app, ["income-statement", "--db", db])
    assert income.exit_code == 0
    assert "Net income" in income.stdout

    sheet = runner.invoke(app, ["balance-sheet", "--db", db])
    assert sheet.exit_code == 0
    assert "balanced" in sheet.stdout

    categories = runner.invoke(app, ["categories", "--db", db])
    assert categories.exit_code == 0
    assert "Rent" in categories.stdout


def test_import_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["import", str(tmp_path / "nope.csv")])
    assert result.exit_code == 1
    # The error is written to stderr (captured separately by Click 8.2+).
    assert "not found" in result.stderr.lower()


def test_accounts_empty(tmp_path: Path) -> None:
    result = runner.invoke(app, ["accounts", "--db", str(tmp_path / "empty.db")])
    assert result.exit_code == 0
    assert "No accounts" in result.stdout


def test_lease_commands(tmp_path: Path) -> None:
    db = str(tmp_path / "rent.db")
    runner.invoke(app, ["import", str(EXAMPLES / "sample_ledger.csv"), "--db", db])

    imported = runner.invoke(app, ["import-lease", str(EXAMPLES / "sample_lease.pdf"), "--db", db])
    assert imported.exit_code == 0
    assert "Imported lease" in imported.stdout

    lease = runner.invoke(app, ["lease", "--db", db])
    assert lease.exit_code == 0
    assert "$1,450.00" in lease.stdout
    assert "Trash Removal Fee" in lease.stdout

    report = runner.invoke(app, ["lease-report", "--db", db])
    assert report.exit_code == 0
    assert "Late Fee" in report.stdout
    assert "match" in report.stdout


def test_lease_report_without_lease(tmp_path: Path) -> None:
    db = str(tmp_path / "nolease.db")
    runner.invoke(app, ["import", str(EXAMPLES / "sample_ledger.csv"), "--db", db])
    result = runner.invoke(app, ["lease-report", "--db", db])
    assert result.exit_code == 1
    assert "no lease" in result.stderr.lower()


def test_import_lease_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["import-lease", str(tmp_path / "nope.pdf")])
    assert result.exit_code == 1
    assert "not found" in result.stderr.lower()
