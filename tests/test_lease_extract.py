"""Unit tests for heuristic lease-term extraction (text-driven, no PDF)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_mcp.lease.extract import extract_lease_terms
from ledger_mcp.lease.models import Confidence

LEASE_TEXT = (
    'This Residential Lease Agreement ("Lease") is entered into between '
    'Riverside Property Management ("Landlord") and John Doe and Jane Doe '
    '("Tenant") for the premises located at 12 Oak Street, Unit 4B ("Premises").\n'
    "The term of this Lease begins on January 1, 2026 and ends on December 31, 2026.\n"
    "Tenant shall pay monthly rent of $2,000.00, due on the 1st day of each month.\n"
    "Tenant shall pay a security deposit of $2,000.00 prior to occupancy.\n"
    "If rent is not received by the 5th day, Tenant shall pay a late fee of $100.00. "
    "A grace period of 5 days applies.\n"
    "Tenant shall pay a Parking Fee of $75.00 per month and a Pet Rent of $50.00 per month.\n"
)


def test_extracts_core_money_fields() -> None:
    terms = extract_lease_terms(LEASE_TEXT)
    assert terms.monthly_rent == Decimal("2000.00")
    assert terms.security_deposit == Decimal("2000.00")
    assert terms.late_fee == Decimal("100.00")
    assert terms.late_fee_grace_days == 5
    assert terms.rent_due_day == 1


def test_extracts_dates() -> None:
    terms = extract_lease_terms(LEASE_TEXT)
    assert terms.lease_start == date(2026, 1, 1)
    assert terms.lease_end == date(2026, 12, 31)


def test_extracts_recurring_fees() -> None:
    terms = extract_lease_terms(LEASE_TEXT)
    fees = {f.name: f.amount for f in terms.recurring_fees}
    assert fees == {"Parking Fee": Decimal("75.00"), "Pet Rent": Decimal("50.00")}


def test_extracts_parties() -> None:
    terms = extract_lease_terms(LEASE_TEXT)
    assert terms.landlord_name == "Riverside Property Management"
    assert terms.tenant_names == ["John Doe", "Jane Doe"]
    assert terms.property_address == "12 Oak Street, Unit 4B"


def test_records_evidence_with_confidence() -> None:
    terms = extract_lease_terms(LEASE_TEXT)
    assert terms.evidence["monthly_rent"].confidence == Confidence.HIGH
    assert "2,000.00" in terms.evidence["monthly_rent"].excerpt


def test_missing_fields_stay_none() -> None:
    terms = extract_lease_terms("This lease has no recognisable financial terms.")
    assert terms.monthly_rent is None
    assert terms.lease_start is None
    assert terms.recurring_fees == []
    assert terms.evidence == {}


def test_page_attribution() -> None:
    pages = ["Rent details on page one.", "monthly rent of $1,200.00 stated here."]
    terms = extract_lease_terms("\n".join(pages), pages)
    assert terms.monthly_rent == Decimal("1200.00")
    assert terms.evidence["monthly_rent"].page == 2
