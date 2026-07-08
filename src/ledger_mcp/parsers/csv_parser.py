"""Generic, column-mapped CSV parser.

Two shapes are supported out of the box:

* **Canonical CSV** — explicit ``entry_type`` and ``category`` columns.
* **Combined-type CSV** — a single ``type`` column such as ``"Charge - Rent"``
  (the resident-ledger vocabulary), enabled via :attr:`CSVColumnMapping.combined_type`.

The column names are fully configurable, which is the extension point for
QuickBooks / Xero style exports that use different headers.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from ..models import RawEntry
from ..money import parse_money
from .base import ParseError, ParseResult, default_registry, parse_date, parse_entry_type
from .excel_parser import split_type

__all__ = ["CSVColumnMapping", "CSVParser"]


@dataclass(frozen=True, slots=True)
class CSVColumnMapping:
    """Maps logical fields to CSV header names (case-insensitive)."""

    date: str = "date"
    amount: str = "amount"
    entry_type: str | None = "entry_type"
    category: str | None = "category"
    combined_type: str | None = None
    description: str | None = "description"
    source: str | None = "source"
    currency: str | None = "currency"
    external_id: str | None = "external_id"
    reported_balance: str | None = "balance"


class CSVParser:
    """Parses delimited text ledgers using a :class:`CSVColumnMapping`."""

    name = "csv"

    def __init__(self, mapping: CSVColumnMapping | None = None) -> None:
        self.mapping = mapping or CSVColumnMapping()

    def can_parse(self, path: Path) -> bool:
        return path.suffix.lower() in {".csv", ".tsv"}

    def parse(self, path: Path) -> ParseResult:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            if reader.fieldnames is None:
                raise ParseError(f"{path.name!r} has no header row")
            field_lookup = {name.strip().lower(): name for name in reader.fieldnames}
            self._validate_headers(field_lookup, path)
            entries = [
                entry
                for raw_row in reader
                if (entry := self._parse_row(raw_row, field_lookup)) is not None
            ]
        return ParseResult(entries=entries, source_name=path.name, parser=self.name)

    def _validate_headers(self, field_lookup: dict[str, str], path: Path) -> None:
        m = self.mapping
        required = [m.date, m.amount]
        if m.combined_type is None and m.entry_type is None:
            raise ParseError("CSVColumnMapping needs either entry_type or combined_type")
        required.append(m.combined_type or m.entry_type or m.date)
        missing = [name for name in required if name.lower() not in field_lookup]
        if missing:
            raise ParseError(
                f"{path.name!r} is missing required column(s): {missing}. "
                f"Found: {sorted(field_lookup)}"
            )

    def _parse_row(
        self, raw_row: dict[str, str | None], field_lookup: dict[str, str]
    ) -> RawEntry | None:
        m = self.mapping

        def value(logical: str | None) -> str | None:
            if logical is None:
                return None
            actual = field_lookup.get(logical.lower())
            if actual is None:
                return None
            cell = raw_row.get(actual)
            return cell.strip() if isinstance(cell, str) else cell

        date_text = value(m.date)
        amount_text = value(m.amount)
        if not date_text or not amount_text:
            return None

        if m.combined_type is not None and (combined := value(m.combined_type)):
            entry_type, category = split_type(combined)
            description = value(m.description) or combined
        else:
            entry_type = parse_entry_type(value(m.entry_type) or "")
            category = value(m.category) or entry_type.value.title()
            description = value(m.description)

        currency = value(m.currency) or "USD"
        balance = value(m.reported_balance)
        return RawEntry(
            txn_date=parse_date(date_text),
            entry_type=entry_type,
            category=category,
            magnitude=parse_money(amount_text),
            description=description,
            source=value(m.source),
            currency=currency,
            external_id=value(m.external_id),
            reported_balance=parse_money(balance) if balance else None,
        )


default_registry.register(CSVParser())
