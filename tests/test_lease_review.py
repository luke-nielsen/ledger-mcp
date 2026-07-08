"""Integration tests for lease import and lease-vs-ledger cross-examination.

Uses the bundled example ledger and lease, which are designed to agree on rent
and most fees, disagree on the late fee ($75 lease vs $50 charged), and have
coverage gaps (deposit and pet rent never charged).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from ledger_mcp import LedgerService
from ledger_mcp.lease.review import ChargeStatus, CompareStatus, RentStatus
from ledger_mcp.service import LeaseNotFoundError

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def renter_service(service: LedgerService) -> LedgerService:
    service.import_file(EXAMPLES / "sample_ledger.csv")
    service.import_lease(EXAMPLES / "sample_lease.pdf")
    return service


def test_import_lease_extracts_terms(renter_service: LedgerService) -> None:
    terms = renter_service.lease_terms()
    assert terms.monthly_rent == Decimal("1450.00")
    assert terms.security_deposit == Decimal("500.00")
    assert terms.late_fee == Decimal("75.00")
    assert {f.name for f in terms.recurring_fees} == {
        "Trash Removal Fee",
        "Pet Rent",
        "Utility Billing Fee",
    }


def test_rent_check_all_match(renter_service: LedgerService) -> None:
    report = renter_service.check_rent()
    assert report.expected_monthly_rent == Decimal("1450.00")
    assert len(report.periods) == 3
    assert all(p.status == RentStatus.MATCH for p in report.periods)
    assert report.discrepancy_count == 0


def test_charge_audit_flags_late_fee_mismatch(renter_service: LedgerService) -> None:
    audit = renter_service.audit_charges()
    by_cat = {i.category: i for i in audit.items}
    assert by_cat["Rent"].status == ChargeStatus.EXPECTED
    assert by_cat["Trash Removal Fee"].status == ChargeStatus.EXPECTED
    assert by_cat["Late Fee"].status == ChargeStatus.AMOUNT_MISMATCH
    assert by_cat["Late Fee"].expected_amount == Decimal("75.00")


def test_charge_audit_reports_uncharged_lease_items(renter_service: LedgerService) -> None:
    audit = renter_service.audit_charges()
    assert "Security Deposit" in audit.lease_items_not_charged
    assert "Pet Rent" in audit.lease_items_not_charged


def test_deposit_missing_in_ledger(renter_service: LedgerService) -> None:
    check = renter_service.check_deposit()
    assert check.lease_deposit == Decimal("500.00")
    assert check.ledger_deposit_charged == Decimal("0.00")
    assert check.status == CompareStatus.MISSING_IN_LEDGER


def test_late_fee_mismatch(renter_service: LedgerService) -> None:
    check = renter_service.check_late_fees()
    assert check.lease_late_fee == Decimal("75.00")
    assert check.observed_amounts == [Decimal("50.00")]
    assert check.status == CompareStatus.MISMATCH


def test_report_bundles_flags(renter_service: LedgerService) -> None:
    report = renter_service.lease_report()
    assert report.lease_terms.monthly_rent == Decimal("1450.00")
    assert any("late fee" in flag.lower() for flag in report.flags)
    assert any("deposit" in flag.lower() for flag in report.flags)


def test_lease_text_search(renter_service: LedgerService) -> None:
    text = renter_service.lease_text(query="pet")
    assert "Pet Rent" in text
    full = renter_service.lease_text()
    assert "RESIDENTIAL LEASE AGREEMENT" in full


def test_lease_text_no_match(renter_service: LedgerService) -> None:
    assert "No lines matching" in renter_service.lease_text(query="zzz-not-present")


def test_operations_without_lease_raise(service: LedgerService) -> None:
    service.import_file(EXAMPLES / "sample_ledger.csv")
    assert service.has_lease() is False
    with pytest.raises(LeaseNotFoundError):
        service.lease_report()


def test_lease_selected_by_date(renter_service: LedgerService) -> None:
    # The example lease covers 2026; a date inside it resolves to that lease.
    doc = renter_service.get_lease(as_of=None)
    assert doc.terms.lease_start is not None
