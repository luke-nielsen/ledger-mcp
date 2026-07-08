"""Heuristic extraction of lease terms from free-form text.

These patterns cover the phrasings common to US residential leases. They are
best-effort by design: anything not matched is simply left unset, and the full
lease text is retained elsewhere so a client can read what the heuristics miss.
Each successful match records :class:`Evidence` (confidence + verbatim excerpt).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from ..money import parse_money
from ..parsers.base import parse_date
from .models import Confidence, Evidence, LeaseFee, LeaseTerms
from .naa import extract_naa_terms, is_naa_form

__all__ = ["extract_lease_terms"]

_MONEY = r"\$\s?[\d,]+(?:\.\d{2})?"
# A date shape: "April 1, 2026" / "Apr 1 2026" / "04/01/2026" / "2026-04-01".
_DATE = r"(?:[A-Za-z]+ \d{1,2},? \d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})"
_LEADING_ARTICLES = {"a", "an", "the", "and"}
_EXCERPT_MAX = 160


def extract_lease_terms(text: str, pages: Sequence[str] | None = None) -> LeaseTerms:
    """Extract structured terms from lease ``text``.

    Args:
        text: Full lease text.
        pages: Optional per-page text, used to attribute a page to each match.
    """
    # Flattened NAA form packets defeat free-text regex (values are detached
    # from labels), so route them to the specialised, anchor-based extractor.
    if is_naa_form(text):
        return extract_naa_terms(text, pages)

    flat = re.sub(r"\s+", " ", text).strip()
    page_texts = [re.sub(r"\s+", " ", p) for p in (pages or [])]
    terms = LeaseTerms()

    _extract_money_field(terms, flat, page_texts, "monthly_rent", _RENT_PATTERNS)
    _extract_money_field(terms, flat, page_texts, "security_deposit", _DEPOSIT_PATTERNS)
    _extract_money_field(terms, flat, page_texts, "late_fee", _LATE_FEE_PATTERNS)
    _extract_dates(terms, flat, page_texts)
    _extract_int_field(terms, flat, page_texts, "rent_due_day", _DUE_DAY_PATTERNS)
    _extract_int_field(terms, flat, page_texts, "late_fee_grace_days", _GRACE_PATTERNS)
    _extract_recurring_fees(terms, flat, page_texts)
    _extract_parties(terms, flat, page_texts)
    return terms


# -- Pattern tables: (regex, confidence) tried in order until one matches. -----

_RENT_PATTERNS = [
    (rf"monthly rent of ({_MONEY})", Confidence.HIGH),
    (rf"base rent (?:of |is )?({_MONEY})", Confidence.HIGH),
    (rf"rent (?:amount |payment |of |in the amount of )({_MONEY})", Confidence.MEDIUM),
    (rf"rent[^.$]{{0,40}}({_MONEY}) per month", Confidence.MEDIUM),
]
_DEPOSIT_PATTERNS = [
    (rf"security deposit of ({_MONEY})", Confidence.HIGH),
    (rf"security deposit (?:in the amount of |is )({_MONEY})", Confidence.HIGH),
    (rf"deposit[^.$]{{0,30}}({_MONEY})", Confidence.MEDIUM),
]
_LATE_FEE_PATTERNS = [
    (rf"late fee of ({_MONEY})", Confidence.HIGH),
    (rf"late charge of ({_MONEY})", Confidence.HIGH),
    (rf"late (?:fee|charge)[^.$]{{0,30}}({_MONEY})", Confidence.MEDIUM),
]
_DUE_DAY_PATTERNS = [
    (r"due on the (\d{1,2})(?:st|nd|rd|th)? day", Confidence.HIGH),
    (r"rent is due (?:on )?the (\d{1,2})(?:st|nd|rd|th)", Confidence.MEDIUM),
]
_GRACE_PATTERNS = [
    (r"grace period of (\d{1,2}) days", Confidence.HIGH),
    (r"not received by the (\d{1,2})(?:st|nd|rd|th) day", Confidence.MEDIUM),
]
# The fee name is the run of Title-Case words immediately before "of $... per
# month" (e.g. "Trash Removal Fee"), which avoids capturing lead-in words such
# as "Tenant shall pay a".
_RECURRING_FEE = re.compile(rf"((?:[A-Z][A-Za-z0-9]* )*[A-Z][A-Za-z0-9]*) of ({_MONEY}) per month")
_TENANT = re.compile(r'([A-Z][\w.\-& ]+?)\s*\("Tenant"\)')
_LANDLORD = re.compile(r'([A-Z][\w.\-& ]+?)\s*\("Landlord"\)')
_ADDRESS = re.compile(r'located at (.+?)\s*\("Premises"\)')


def _extract_money_field(
    terms: LeaseTerms,
    flat: str,
    pages: Sequence[str],
    field: str,
    patterns: list[tuple[str, Confidence]],
) -> None:
    match = _first_match(flat, patterns)
    if match is None:
        return
    regex_match, confidence = match
    setattr(terms, field, parse_money(regex_match.group(1)))
    terms.evidence[field] = _evidence(regex_match, pages, confidence)


def _extract_int_field(
    terms: LeaseTerms,
    flat: str,
    pages: Sequence[str],
    field: str,
    patterns: list[tuple[str, Confidence]],
) -> None:
    match = _first_match(flat, patterns)
    if match is None:
        return
    regex_match, confidence = match
    setattr(terms, field, int(regex_match.group(1)))
    terms.evidence[field] = _evidence(regex_match, pages, confidence)


def _extract_dates(terms: LeaseTerms, flat: str, pages: Sequence[str]) -> None:
    combined = re.search(
        rf"(?:begins?|commenc\w+|start\w*) on ({_DATE})"
        rf".{{0,20}}?(?:ends?|expir\w+|terminat\w+) on ({_DATE})",
        flat,
        re.IGNORECASE,
    )
    if combined:
        start = _try_date(combined.group(1))
        end = _try_date(combined.group(2))
        if start is not None:
            terms.lease_start = start
            terms.evidence["lease_start"] = _evidence(combined, pages, Confidence.HIGH)
        if end is not None:
            terms.lease_end = end
            terms.evidence["lease_end"] = _evidence(combined, pages, Confidence.HIGH)
        if start is not None or end is not None:
            return

    for field, pattern in (
        ("lease_start", r"(?:commencement|start|beginning)[^.]{0,40}?([A-Z][a-z]+ \d{1,2}, \d{4})"),
        (
            "lease_end",
            r"(?:expiration|end|ending|termination)[^.]{0,40}?([A-Z][a-z]+ \d{1,2}, \d{4})",
        ),
    ):
        match = re.search(pattern, flat, re.IGNORECASE)
        if match and (parsed := _try_date(match.group(1))) is not None:
            setattr(terms, field, parsed)
            terms.evidence[field] = _evidence(match, pages, Confidence.MEDIUM)


def _extract_recurring_fees(terms: LeaseTerms, flat: str, pages: Sequence[str]) -> None:
    seen: set[str] = set()
    for match in _RECURRING_FEE.finditer(flat):
        name = _clean_fee_name(match.group(1))
        if not name or name.lower() in {"rent", "base rent", "monthly rent"}:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        terms.recurring_fees.append(
            LeaseFee(
                name=name,
                amount=parse_money(match.group(2)),
                cadence="monthly",
                evidence=_evidence(match, pages, Confidence.MEDIUM),
            )
        )


def _extract_parties(terms: LeaseTerms, flat: str, pages: Sequence[str]) -> None:
    if (tenant := _TENANT.search(flat)) is not None:
        names = re.split(r"\s+and\s+|\s*&\s*", tenant.group(1).strip())
        terms.tenant_names = [n.strip() for n in names if n.strip()]
        terms.evidence["tenant_names"] = _evidence(tenant, pages, Confidence.MEDIUM)
    if (landlord := _LANDLORD.search(flat)) is not None:
        terms.landlord_name = landlord.group(1).strip()
        terms.evidence["landlord_name"] = _evidence(landlord, pages, Confidence.MEDIUM)
    if (address := _ADDRESS.search(flat)) is not None:
        terms.property_address = address.group(1).strip()
        terms.evidence["property_address"] = _evidence(address, pages, Confidence.MEDIUM)


# -- Helpers -------------------------------------------------------------------


def _first_match(
    flat: str, patterns: list[tuple[str, Confidence]]
) -> tuple[re.Match[str], Confidence] | None:
    for pattern, confidence in patterns:
        match = re.search(pattern, flat, re.IGNORECASE)
        if match is not None:
            return match, confidence
    return None


def _clean_fee_name(raw: str) -> str:
    tokens = raw.strip().split()
    while tokens and tokens[0].lower() in _LEADING_ARTICLES:
        tokens.pop(0)
    return " ".join(tokens).strip()


def _try_date(raw: str) -> date | None:
    try:
        return parse_date(raw.strip())
    except Exception:
        return None


def _evidence(match: re.Match[str], pages: Sequence[str], confidence: Confidence) -> Evidence:
    excerpt = match.group(0).strip()
    if len(excerpt) > _EXCERPT_MAX:
        excerpt = excerpt[:_EXCERPT_MAX].rstrip() + "…"
    return Evidence(confidence=confidence, excerpt=excerpt, page=_page_of(match.group(0), pages))


def _page_of(snippet: str, pages: Sequence[str]) -> int | None:
    needle = re.sub(r"\s+", " ", snippet).strip()
    for index, page in enumerate(pages, start=1):
        if needle and needle in page:
            return index
    return None
