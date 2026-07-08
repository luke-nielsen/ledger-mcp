"""Tests for parsers, the registry and shared helpers."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from ledger_mcp.models import EntryType
from ledger_mcp.parsers import CSVParser, ExcelLedgerParser, default_registry, parse_date
from ledger_mcp.parsers.base import ParseError, ParserRegistry, parse_entry_type
from ledger_mcp.parsers.csv_parser import CSVColumnMapping
from ledger_mcp.parsers.excel_parser import split_type

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-07-01", date(2026, 7, 1)),
        ("07/01/2026", date(2026, 7, 1)),
        ("Jul 1, 2026", date(2026, 7, 1)),
        ("July 1, 2026", date(2026, 7, 1)),
    ],
)
def test_parse_date(text: str, expected: date) -> None:
    assert parse_date(text) == expected


def test_parse_date_invalid() -> None:
    with pytest.raises(ParseError):
        parse_date("not-a-date")


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("Charge", EntryType.CHARGE),
        ("payment", EntryType.PAYMENT),
        ("Credit", EntryType.CREDIT),
        ("Refund", EntryType.REFUND),
        ("adjustment", EntryType.ADJUSTMENT),
        ("mystery", EntryType.CHARGE),  # default
    ],
)
def test_parse_entry_type(token: str, expected: EntryType) -> None:
    assert parse_entry_type(token) == expected


@pytest.mark.parametrize(
    ("raw_type", "expected"),
    [
        ("Charge - Rent", (EntryType.CHARGE, "Rent")),
        ("Credit - Concession", (EntryType.CREDIT, "Concession")),
        ("Payment - eCheck 8961", (EntryType.PAYMENT, "eCheck")),
        ("Payment - eCheck 0375", (EntryType.PAYMENT, "eCheck")),
        ("Charge - Vacant Cost Recovery Fee", (EntryType.CHARGE, "Vacant Cost Recovery Fee")),
    ],
)
def test_split_type(raw_type: str, expected: tuple[EntryType, str]) -> None:
    assert split_type(raw_type) == expected


def test_csv_parser_reads_example() -> None:
    result = CSVParser().parse(EXAMPLES / "sample_ledger.csv")
    assert result.parser == "csv"
    assert len(result) == 16
    first = result.entries[0]
    assert first.entry_type == EntryType.CHARGE
    assert first.category == "Rent"
    assert first.reported_balance is not None


def test_csv_parser_combined_type(tmp_path: Path) -> None:
    path = tmp_path / "combined.csv"
    path.write_text(
        "when,kind,amt\n2026-01-01,Charge - Rent,100.00\n2026-01-02,Payment - eCheck 1,90.00\n"
    )
    mapping = CSVColumnMapping(date="when", combined_type="kind", amount="amt", entry_type=None)
    entries = CSVParser(mapping).parse(path).entries
    assert entries[0].category == "Rent"
    assert entries[1].entry_type == EntryType.PAYMENT
    assert entries[1].category == "eCheck"


def test_csv_parser_missing_columns(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("foo,bar\n1,2\n")
    with pytest.raises(ParseError):
        CSVParser().parse(path)


def test_excel_parser_reads_example() -> None:
    result = ExcelLedgerParser().parse(EXAMPLES / "resident_ledger.xlsx")
    assert result.parser == "resident-xlsx"
    assert len(result) == 16
    assert result.metadata.get("property") == "Example Apartments"
    categories = {e.category for e in result.entries}
    assert "Rent" in categories
    assert "eCheck" in categories


def test_registry_autoselect() -> None:
    assert default_registry.for_file(Path("x.csv")).name == "csv"
    assert default_registry.for_file(Path("x.xlsx")).name == "resident-xlsx"


def test_registry_unknown_format() -> None:
    registry = ParserRegistry()
    with pytest.raises(ParseError):
        registry.for_file(Path("x.qif"))
    with pytest.raises(ParseError):
        registry.get("nope")
