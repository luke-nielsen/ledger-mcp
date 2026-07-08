"""Tests for validation and reconciliation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_mcp.models import EntryType, RawEntry
from ledger_mcp.validation import reconcile, validate_entries


def _entry(
    entry_type: EntryType, magnitude: str, *, balance: str | None = None, day: date | None = None
) -> RawEntry:
    return RawEntry(
        txn_date=day or date(2026, 1, 1),
        entry_type=entry_type,
        category="Rent",
        magnitude=Decimal(magnitude),
        reported_balance=Decimal(balance) if balance is not None else None,
    )


def test_validate_flags_zero_amount_as_warning() -> None:
    result = validate_entries([_entry(EntryType.CHARGE, "0")])
    assert result.ok
    assert len(result.valid) == 1
    assert any("zero-amount" in w.message for w in result.warnings)


def test_validate_far_future_date_warns_but_keeps() -> None:
    result = validate_entries(
        [_entry(EntryType.CHARGE, "10", day=date(2030, 1, 1))],
        today=date(2026, 1, 1),
    )
    assert result.ok
    assert result.valid
    assert result.warnings


def test_reconcile_none_without_balances() -> None:
    assert reconcile([_entry(EntryType.CHARGE, "10")]) is None


def test_reconcile_signed_chronological() -> None:
    entries = [
        _entry(EntryType.CHARGE, "100", balance="100.00", day=date(2026, 1, 1)),
        _entry(EntryType.PAYMENT, "40", balance="60.00", day=date(2026, 1, 2)),
    ]
    assert reconcile(entries) is True


def test_reconcile_vendor_cumulative_magnitude_model() -> None:
    # Reported balance = cumulative magnitude of *preceding* rows (exclusive),
    # in file order — the resident-portal display style.
    entries = [
        _entry(EntryType.CHARGE, "10", balance="0.00"),
        _entry(EntryType.CHARGE, "25", balance="10.00"),
        _entry(EntryType.CHARGE, "5", balance="35.00"),
    ]
    assert reconcile(entries) is True


def test_reconcile_unrecognised_returns_none() -> None:
    entries = [
        _entry(EntryType.CHARGE, "10", balance="999.00"),
        _entry(EntryType.CHARGE, "25", balance="123.45"),
    ]
    assert reconcile(entries) is None
