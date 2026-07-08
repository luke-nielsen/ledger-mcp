"""Specialised extractor for National Apartment Association (NAA) lease forms.

NAA leases are the most common US apartment lease. When exported as a signed
packet the AcroForm fields are *flattened*, so the filled-in values land in the
page text **positionally detached from their labels** (and checkboxes render as
symbol-font glyphs). Free-text regex therefore misreads them badly — e.g. a
stray "$8.95 per month" from a utility addendum looks like the rent.

Rather than guess a fragile label→value mapping, this extractor only reads the
handful of fields that have unambiguous, repeated anchors:

* **Base Monthly Rent** — the first standalone money value inside the NAA
  "Rental Pricing Disclosure" table (high confidence).
* **Landlord / Owner** — the most frequently repeated company entity name.
* **Tenants** — the most frequently repeated full-name line (signers recur on
  every page of a signed packet).
* **Property address** — the most frequent street-address line.
* **Lease start** — the disclosure's Effective Date (the first date on page 1).

Everything else (deposit, late fee, term end, due day) stays unset; those live on
the disclosure/contract in a form-specific layout best read via ``get_lease_text``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from ..money import parse_money
from ..parsers.base import parse_date
from .models import Confidence, Evidence, LeaseTerms

__all__ = ["extract_naa_terms", "is_naa_form"]

_MARKERS = ("National Apartment Association", "Total Monthly Cost of Rental")

_STANDALONE_MONEY = re.compile(r"(?m)^\s*([\d,]+\.\d{2})\s*$")
_COMPANY = re.compile(
    r"\b([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,4} "
    r"(?:LLC|L\.L\.C\.|Inc\.?|LP|L\.P\.|Apartments|Management|Properties|"
    r"Partners|Trust|Communities|Realty|Residential))\b"
)
# Boilerplate entities to ignore when choosing the landlord (the NAA copyright
# footer and government references appear on every page and would otherwise win).
_COMPANY_EXCLUSIONS = ("association", "national apartment", "emergency", "federal")
_FULL_NAME_LINE = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z]+)+(?:, [A-Z][a-z]+(?: [A-Z][a-z]+)+)+")
_ADDRESS_LINE = re.compile(r"^\d{2,6} [A-Z][A-Za-z0-9 #.'-]{3,40}$")
_ADDRESS_HINT = re.compile(
    r"\b(?:St|Street|Ave|Avenue|Blvd|Dr|Drive|Rd|Road|Way|Ln|Lane|Ct|Court|"
    r"Point|Crest|Circle|Cir|Place|Pl|Terrace|Ter|Century)\b"
)
_DATE = re.compile(r"\b(?:[A-Za-z]+ \d{1,2},? \d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")
# Words that disqualify a "full name" line from being tenant names.
_NON_NAME_WORDS = {
    "property",
    "manager",
    "association",
    "apartment",
    "lease",
    "contract",
    "resident",
    "residents",
    "owner",
    "landlord",
    "agent",
    "page",
    "national",
    "disclosure",
    "addendum",
    "community",
    "colorado",
    "emergency",
    "management",
}


def is_naa_form(text: str) -> bool:
    """Whether ``text`` looks like a National Apartment Association lease."""
    return any(marker in text for marker in _MARKERS)


def extract_naa_terms(text: str, pages: Sequence[str] | None = None) -> LeaseTerms:
    """Extract the reliably-anchored fields from an NAA lease packet."""
    terms = LeaseTerms()
    _extract_rent(terms, text)
    _extract_landlord(terms, text)
    _extract_tenants(terms, text)
    _extract_address(terms, text)
    _extract_effective_date(terms, pages)
    return terms


def _extract_rent(terms: LeaseTerms, text: str) -> None:
    idx = text.find("Base Monthly Rent")
    if idx == -1:
        return
    footer = text.find("National Apartment Association", idx)
    window = text[idx : footer if footer != -1 else idx + 2000]
    match = _STANDALONE_MONEY.search(window)
    if match is None:
        return
    terms.monthly_rent = parse_money(match.group(1))
    terms.evidence["monthly_rent"] = Evidence(
        confidence=Confidence.HIGH,
        excerpt=f"Base Monthly Rent … {match.group(1)}",
        page=1,
    )


def _extract_landlord(terms: LeaseTerms, text: str) -> None:
    counts = Counter(
        name
        for name in _COMPANY.findall(text)
        if not any(bad in name.lower() for bad in _COMPANY_EXCLUSIONS)
    )
    if not counts:
        return
    name, _ = counts.most_common(1)[0]
    terms.landlord_name = name.strip()
    terms.evidence["landlord_name"] = Evidence(confidence=Confidence.HIGH, excerpt=name.strip())


def _extract_tenants(terms: LeaseTerms, text: str) -> None:
    counts: Counter[str] = Counter()
    for line in text.splitlines():
        stripped = line.strip()
        if _FULL_NAME_LINE.fullmatch(stripped) and not _has_non_name_word(stripped):
            counts[stripped] += 1
    if not counts:
        return
    best, _ = counts.most_common(1)[0]
    terms.tenant_names = [name.strip() for name in best.split(",") if name.strip()]
    terms.evidence["tenant_names"] = Evidence(confidence=Confidence.MEDIUM, excerpt=best)


def _extract_address(terms: LeaseTerms, text: str) -> None:
    counts: Counter[str] = Counter()
    for line in text.splitlines():
        stripped = line.strip()
        if _ADDRESS_LINE.fullmatch(stripped) and _ADDRESS_HINT.search(stripped):
            counts[stripped] += 1
    if not counts:
        return
    # Prefer the longest of the most-frequent candidates (fuller address).
    top = max(counts, key=lambda line: (counts[line], len(line)))
    terms.property_address = top
    terms.evidence["property_address"] = Evidence(confidence=Confidence.MEDIUM, excerpt=top)


def _extract_effective_date(terms: LeaseTerms, pages: Sequence[str] | None) -> None:
    if not pages:
        return
    # The disclosure's Effective Date is the first *parseable* date on page 1;
    # try each candidate so an unparseable near-match doesn't stop the search.
    for match in _DATE.finditer(pages[0]):
        try:
            parsed = parse_date(match.group(0))
        except Exception:
            continue
        terms.lease_start = parsed
        terms.evidence["lease_start"] = Evidence(
            confidence=Confidence.MEDIUM,
            excerpt=f"Effective Date: {match.group(0)}",
            page=1,
        )
        return


def _has_non_name_word(line: str) -> bool:
    lowered = line.lower()
    return any(word in lowered for word in _NON_NAME_WORDS)
