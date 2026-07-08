"""Tests for canonical models and the sign convention."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from ledger_mcp.models import (
    SIGN_BY_ENTRY_TYPE,
    EntryType,
    RawEntry,
    Transaction,
    signed_amount,
)


@pytest.mark.parametrize(
    ("entry_type", "expected_sign"),
    [
        (EntryType.CHARGE, 1),
        (EntryType.ADJUSTMENT, 1),
        (EntryType.PAYMENT, -1),
        (EntryType.CREDIT, -1),
        (EntryType.REFUND, -1),
    ],
)
def test_sign_convention(entry_type: EntryType, expected_sign: int) -> None:
    assert SIGN_BY_ENTRY_TYPE[entry_type] == expected_sign
    assert signed_amount(entry_type, Decimal("10")) == Decimal("10.00") * expected_sign


def test_signed_amount_ignores_incoming_sign() -> None:
    # A parser passing a negative magnitude must not double-negate a payment.
    assert signed_amount(EntryType.PAYMENT, Decimal("-100")) == Decimal("-100.00")


def test_raw_entry_quantises_and_strips() -> None:
    entry = RawEntry(
        txn_date=date(2026, 1, 1),
        entry_type=EntryType.CHARGE,
        category="  Rent  ",
        magnitude=Decimal("10.1"),
    )
    assert entry.category == "Rent"
    assert entry.magnitude == Decimal("10.10")


def test_raw_entry_requires_category() -> None:
    with pytest.raises(ValidationError):
        RawEntry(
            txn_date=date(2026, 1, 1),
            entry_type=EntryType.CHARGE,
            category="",
            magnitude=Decimal("1"),
        )


def test_transaction_magnitude() -> None:
    txn = Transaction(
        txn_date=date(2026, 1, 1),
        entry_type=EntryType.PAYMENT,
        category="eCheck",
        account="Accounts Payable",
        amount=Decimal("-100"),
    )
    assert txn.magnitude == Decimal("100.00")
