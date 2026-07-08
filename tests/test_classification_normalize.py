"""Tests for classification and normalization."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_mcp.classification import ClassificationRuleset
from ledger_mcp.models import AccountType, EntryType, RawEntry
from ledger_mcp.normalize import normalize_entries, normalize_entry


def _entry(entry_type: EntryType, category: str, magnitude: str = "10") -> RawEntry:
    return RawEntry(
        txn_date=date(2026, 1, 1),
        entry_type=entry_type,
        category=category,
        magnitude=Decimal(magnitude),
    )


def test_default_classification() -> None:
    ruleset = ClassificationRuleset()
    assert ruleset.classify(_entry(EntryType.CHARGE, "Rent")).type == AccountType.EXPENSE
    assert ruleset.classify(_entry(EntryType.CREDIT, "Concession")).type == AccountType.INCOME
    payment = ruleset.classify(_entry(EntryType.PAYMENT, "eCheck"))
    assert payment.type == AccountType.LIABILITY
    assert payment.name == "Accounts Payable"
    assert ruleset.classify(_entry(EntryType.REFUND, "Refund")).name == "Accounts Payable"


def test_category_override() -> None:
    ruleset = ClassificationRuleset(category_overrides={"security deposit": AccountType.ASSET})
    account = ruleset.classify(_entry(EntryType.CHARGE, "Security Deposit"))
    assert account.type == AccountType.ASSET
    assert account.name == "Security Deposit"


def test_normalize_applies_sign_and_account() -> None:
    ruleset = ClassificationRuleset()
    charge = normalize_entry(_entry(EntryType.CHARGE, "Rent", "100"), ruleset)
    payment = normalize_entry(_entry(EntryType.PAYMENT, "eCheck", "100"), ruleset)
    assert charge.transaction.amount == Decimal("100.00")
    assert charge.account.type == AccountType.EXPENSE
    assert payment.transaction.amount == Decimal("-100.00")
    assert payment.account.name == "Accounts Payable"


def test_normalize_entries_preserves_order() -> None:
    ruleset = ClassificationRuleset()
    entries = [_entry(EntryType.CHARGE, "A"), _entry(EntryType.CHARGE, "B")]
    normalized = normalize_entries(entries, ruleset)
    assert [n.transaction.category for n in normalized] == ["A", "B"]
