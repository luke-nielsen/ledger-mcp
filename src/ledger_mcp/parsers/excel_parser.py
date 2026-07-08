"""Parser for resident/property ledger statements exported as ``.xlsx``.

This targets the common rent-portal "Full Ledger" layout: a few free-text
metadata rows, then a ``Date | Type | Source | Charges / Payments | Balance``
table where ``Type`` looks like ``"Charge - Rent"`` / ``"Payment - eCheck 8961"``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from ..models import EntryType, RawEntry
from ..money import parse_money
from .base import ParseError, ParseResult, default_registry, parse_date, parse_entry_type

__all__ = ["ExcelLedgerParser", "split_type"]

_HEADER_KEYS = {"date", "type"}
_AMOUNT_HEADERS = {"charges / payments", "charges/payments", "amount", "charge / payment"}


def split_type(raw_type: str) -> tuple[EntryType, str]:
    """Split a ``"Charge - Rent"`` style label into (entry_type, category).

    For payments/refunds the trailing reference digits (``eCheck 8961``) are
    dropped so that entries group by method (``eCheck``).
    """
    text = raw_type.strip()
    if " - " in text:
        prefix, remainder = text.split(" - ", 1)
        entry_type = parse_entry_type(prefix)
        category = remainder.strip()
    else:
        entry_type = parse_entry_type(text)
        category = text

    if entry_type in {EntryType.PAYMENT, EntryType.REFUND}:
        tokens = [tok for tok in category.split() if not tok.isdigit()]
        category = " ".join(tokens).strip() or entry_type.value.title()
    return entry_type, category or entry_type.value.title()


class ExcelLedgerParser:
    """Parses ``.xlsx`` resident ledger statements."""

    name = "resident-xlsx"

    def can_parse(self, path: Path) -> bool:
        return path.suffix.lower() in {".xlsx", ".xlsm"}

    def parse(self, path: Path) -> ParseResult:
        workbook = load_workbook(path, data_only=True, read_only=True)
        try:
            worksheet = workbook.active
            if worksheet is None:  # pragma: no cover - defensive
                raise ParseError(f"No active worksheet in {path.name!r}")
            rows = [list(row) for row in worksheet.iter_rows(values_only=True)]
        finally:
            workbook.close()

        metadata = _collect_metadata(rows)
        header_index, columns = _find_header(rows)
        entries = self._parse_rows(rows[header_index + 1 :], columns, metadata)
        return ParseResult(
            entries=entries,
            source_name=path.name,
            parser=self.name,
            metadata=metadata,
        )

    def _parse_rows(
        self,
        data_rows: Sequence[Sequence[object]],
        columns: dict[str, int],
        metadata: dict[str, str],
    ) -> list[RawEntry]:
        default_currency = "USD"
        entries: list[RawEntry] = []
        for row in data_rows:
            raw_date = _cell(row, columns.get("date"))
            raw_type = _cell(row, columns.get("type"))
            raw_amount = _cell(row, columns.get("amount"))
            if not raw_date or not raw_type or raw_amount in (None, ""):
                continue  # skip blank / total rows

            txn_date = parse_date(raw_date if isinstance(raw_date, date) else str(raw_date))
            entry_type, category = split_type(str(raw_type))
            entries.append(
                RawEntry(
                    txn_date=txn_date,
                    entry_type=entry_type,
                    category=category,
                    magnitude=parse_money(_as_money_text(raw_amount)),
                    description=str(raw_type).strip(),
                    source=_optional_str(_cell(row, columns.get("source"))),
                    currency=default_currency,
                    reported_balance=_optional_money(_cell(row, columns.get("balance"))),
                    raw={"property": metadata.get("property", "")},
                )
            )
        return entries


def _collect_metadata(rows: Sequence[Sequence[object]]) -> dict[str, str]:
    """Extract ``Key: value`` style metadata from the pre-header rows."""
    metadata: dict[str, str] = {}
    for row in rows:
        first = _cell(row, 0)
        if not isinstance(first, str) or ":" not in first:
            continue
        key, _, value = first.partition(":")
        key = key.strip().lower()
        if key in {"property", "resident", "period", "generated"}:
            metadata[key] = value.strip()
    return metadata


def _find_header(rows: Sequence[Sequence[object]]) -> tuple[int, dict[str, int]]:
    """Locate the table header row and map logical columns to indices."""
    for index, row in enumerate(rows):
        labels = {str(cell).strip().lower() for cell in row if cell is not None}
        if _HEADER_KEYS.issubset(labels):
            return index, _map_columns(row)
    raise ParseError("Could not locate a 'Date'/'Type' header row in the worksheet")


def _map_columns(header: Sequence[object]) -> dict[str, int]:
    columns: dict[str, int] = {}
    for idx, cell in enumerate(header):
        if cell is None:
            continue
        label = str(cell).strip().lower()
        if label == "date":
            columns["date"] = idx
        elif label == "type":
            columns["type"] = idx
        elif label == "source":
            columns["source"] = idx
        elif label in _AMOUNT_HEADERS:
            columns["amount"] = idx
        elif label == "balance":
            columns["balance"] = idx
    if "amount" not in columns:
        raise ParseError("Could not find a charges/amount column in the worksheet")
    return columns


def _cell(row: Sequence[object], index: int | None) -> object:
    if index is None or index >= len(row):
        return None
    return row[index]


def _as_money_text(value: object) -> str:
    return value if isinstance(value, str) else str(value)


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_money(value: object):  # type: ignore[no-untyped-def]
    if value in (None, ""):
        return None
    return parse_money(_as_money_text(value))


default_registry.register(ExcelLedgerParser())
