"""Tests for the National Apartment Association (NAA) flattened-form extractor.

The real-world NAA packet is a flattened 82-page PDF whose fill-in values are
positionally detached from their labels; this fixture reproduces that structure
(disclosure value block, repeated boilerplate, repeated signer/address lines)
without shipping any personal data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_mcp.lease.extract import extract_lease_terms
from ledger_mcp.lease.models import Confidence
from ledger_mcp.lease.naa import is_naa_form

# Page 1: the "Rental Pricing Disclosure" — labels first, filled values dumped
# at the bottom (rent, then the effective date), then the NAA footer.
_PAGE1 = """RENTAL PRICING DISCLOSURE
Effective Date: ______________
1. Total Monthly Cost of Rental
Base Monthly Rent $ Fixed Charge for occupancy of the premises Landlord
$
$
Security Deposit $ Fixed Yes Landlord
Late Fee $
1450.00
Attached Garage
Summit Ridge LLC
05/01/2026
20.00
1000.00
© 2026, National Apartment Association, Inc. - 1/2026, Colorado Page 1 of 3"""

# Later pages repeat the signer names, address and boilerplate on every page.
_PAGE2 = """APARTMENT LEASE CONTRACT
Federal Emergency Management program applies.
Federal Emergency Management notice.
Federal Emergency Management flood zone.
Summit Ridge LLC
Summit Ridge LLC
123 Main Street # 4B
123 Main Street # 4B
123 Main Street # 4B
John Renter, Jane Renter
John Renter, Jane Renter
John Renter, Jane Renter
© 2026, National Apartment Association, Inc. - 1/2026, Colorado Page 2 of 3"""

_PAGES = [_PAGE1, _PAGE2]
_TEXT = "\n".join(_PAGES)


def test_is_naa_form() -> None:
    assert is_naa_form(_TEXT) is True
    assert is_naa_form("An ordinary lease agreement with no NAA markers.") is False


def test_naa_routes_through_specialised_extractor() -> None:
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.monthly_rent == Decimal("1450.00")
    assert terms.evidence["monthly_rent"].confidence == Confidence.HIGH


def test_landlord_ignores_boilerplate() -> None:
    # FEMA appears more often than the real landlord but must be excluded, and
    # the NAA footer ("National Apartment Association") must never win.
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.landlord_name == "Summit Ridge LLC"


def test_tenants_from_repeated_signer_line() -> None:
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.tenant_names == ["John Renter", "Jane Renter"]


def test_address_extracted() -> None:
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.property_address == "123 Main Street # 4B"


def test_effective_date_as_lease_start() -> None:
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.lease_start == date(2026, 5, 1)


def test_ambiguous_fields_left_unset() -> None:
    # Deposit/late fee are positionally ambiguous in flattened forms: better
    # unset (read via get_lease_text) than confidently wrong.
    terms = extract_lease_terms(_TEXT, _PAGES)
    assert terms.security_deposit is None
    assert terms.late_fee is None
