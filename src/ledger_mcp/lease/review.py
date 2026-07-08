"""Deterministic cross-examination of a ledger against a lease.

Everything here is exact Decimal arithmetic over stored data — no guessing. The
lease *terms* may have been extracted heuristically (with confidence), but the
*comparisons* built on them are deterministic and reproducible. The results are
designed to give an MCP client rich, trustworthy context: what the lease says,
what the ledger shows, and precisely where they agree or diverge.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from ..db import LedgerRepository, TransactionFilter
from ..models import EntryType
from ..money import ZERO
from .models import LeaseDocument, LeaseTerms

__all__ = [
    "ChargeAuditItem",
    "ChargeAuditReport",
    "ChargeStatus",
    "CompareStatus",
    "DepositCheck",
    "LateFeeCheck",
    "LeaseLedgerReport",
    "RentCheckReport",
    "RentPeriodCheck",
    "RentStatus",
    "audit_charges",
    "build_report",
    "check_late_fees",
    "check_rent_charges",
    "check_security_deposit",
]

# Generic words removed before comparing fee/category names by token overlap.
_STOPWORDS = {"fee", "fees", "monthly", "charge", "charges", "the", "of", "and", "per", "month"}
_RENT_ALIASES = {"rent", "base rent", "monthly rent"}


class RentStatus(enum.StrEnum):
    MATCH = "match"
    OVERCHARGED = "overcharged"
    UNDERCHARGED = "undercharged"
    MISSING = "missing"
    UNKNOWN = "unknown"


class ChargeStatus(enum.StrEnum):
    EXPECTED = "expected"
    """Matches base rent, the deposit, or a named recurring fee in the lease."""
    REFERENCED = "referenced"
    """Not a fixed fee, but the category is mentioned in the lease text."""
    AMOUNT_MISMATCH = "amount_mismatch"
    """Matched a lease item, but the charged amount differs from the lease."""
    UNEXPECTED = "unexpected"
    """No corresponding rent, deposit, fee or mention found in the lease."""


class CompareStatus(enum.StrEnum):
    MATCH = "match"
    MISMATCH = "mismatch"
    MISSING_IN_LEDGER = "missing_in_ledger"
    NOT_IN_LEASE = "not_in_lease"
    UNKNOWN = "unknown"


class RentPeriodCheck(BaseModel):
    month: str  # YYYY-MM
    expected: Decimal | None
    charged: Decimal
    difference: Decimal | None
    status: RentStatus


class RentCheckReport(BaseModel):
    expected_monthly_rent: Decimal | None
    periods: list[RentPeriodCheck]
    total_expected: Decimal
    total_charged: Decimal
    discrepancy_count: int
    notes: list[str] = Field(default_factory=list)


class ChargeAuditItem(BaseModel):
    category: str
    total_charged: Decimal
    count: int
    observed_amounts: list[Decimal]
    matched_to: str | None
    expected_amount: Decimal | None
    status: ChargeStatus


class ChargeAuditReport(BaseModel):
    items: list[ChargeAuditItem]
    unexpected_categories: list[str]
    lease_items_not_charged: list[str]


class DepositCheck(BaseModel):
    lease_deposit: Decimal | None
    ledger_deposit_charged: Decimal
    difference: Decimal | None
    status: CompareStatus


class LateFeeCheck(BaseModel):
    lease_late_fee: Decimal | None
    grace_days: int | None
    ledger_late_fee_total: Decimal
    ledger_late_fee_count: int
    observed_amounts: list[Decimal]
    status: CompareStatus
    policy_excerpt: str | None = None


class LeaseLedgerReport(BaseModel):
    """The bundled context object: lease terms + every cross-check + flags."""

    lease_source: str
    lease_terms: LeaseTerms
    rent_check: RentCheckReport
    charge_audit: ChargeAuditReport
    deposit_check: DepositCheck
    late_fee_check: LateFeeCheck
    flags: list[str]
    """Human-readable notable findings, most useful for the client to relay."""


# -- Rent -----------------------------------------------------------------------


def check_rent_charges(
    repo: LedgerRepository,
    terms: LeaseTerms,
    *,
    start: date | None = None,
    end: date | None = None,
) -> RentCheckReport:
    """Compare each month's rent charges to the lease's monthly rent."""
    expected = terms.monthly_rent
    ledger_min, ledger_max = repo.date_bounds()
    notes: list[str] = []
    if ledger_min is None or ledger_max is None:
        notes.append("no transactions in ledger")
        return RentCheckReport(
            expected_monthly_rent=expected,
            periods=[],
            total_expected=ZERO,
            total_charged=ZERO,
            discrepancy_count=0,
            notes=notes,
        )

    window_start = max(d for d in (start, terms.lease_start, ledger_min) if d is not None)
    window_end = min(d for d in (end, terms.lease_end, ledger_max) if d is not None)
    if expected is None:
        notes.append("lease monthly rent unknown; showing charged amounts only")

    charged_by_month = _sum_by_month(
        repo, TransactionFilter(entry_types=[EntryType.CHARGE]), predicate=_is_rent
    )

    periods: list[RentPeriodCheck] = []
    total_charged = ZERO
    discrepancies = 0
    for month in _iter_months(window_start, window_end):
        charged = charged_by_month.get(month, ZERO)
        total_charged += charged
        status, difference = _rent_status(expected, charged)
        if status not in {RentStatus.MATCH, RentStatus.UNKNOWN}:
            discrepancies += 1
        periods.append(
            RentPeriodCheck(
                month=month,
                expected=expected,
                charged=charged,
                difference=difference,
                status=status,
            )
        )

    total_expected = (expected * len(periods)) if expected is not None else ZERO
    return RentCheckReport(
        expected_monthly_rent=expected,
        periods=periods,
        total_expected=total_expected,
        total_charged=total_charged,
        discrepancy_count=discrepancies,
        notes=notes,
    )


def _rent_status(expected: Decimal | None, charged: Decimal) -> tuple[RentStatus, Decimal | None]:
    if expected is None:
        return RentStatus.UNKNOWN, None
    difference = charged - expected
    if charged == ZERO:
        return RentStatus.MISSING, difference
    if difference == ZERO:
        return RentStatus.MATCH, difference
    return (RentStatus.OVERCHARGED if difference > ZERO else RentStatus.UNDERCHARGED), difference


# -- Charge audit ---------------------------------------------------------------


def audit_charges(repo: LedgerRepository, doc: LeaseDocument) -> ChargeAuditReport:
    """Classify every ledger charge category against the lease."""
    terms = doc.terms
    text_lower = doc.text.lower()
    aggregates = _aggregate_charges(repo)

    items: list[ChargeAuditItem] = []
    matched_fee_names: set[str] = set()
    deposit_seen = False
    rent_seen = False

    for category, (total, count, amounts) in aggregates.items():
        matched_to, expected, status = _classify_charge(category, amounts, terms, text_lower)
        if matched_to == "base rent":
            rent_seen = True
        elif matched_to == "security deposit":
            deposit_seen = True
        elif matched_to is not None and matched_to in {f.name for f in terms.recurring_fees}:
            matched_fee_names.add(matched_to)
        items.append(
            ChargeAuditItem(
                category=category,
                total_charged=total,
                count=count,
                observed_amounts=amounts,
                matched_to=matched_to,
                expected_amount=expected,
                status=status,
            )
        )

    items.sort(key=lambda i: i.total_charged, reverse=True)
    unexpected = [i.category for i in items if i.status == ChargeStatus.UNEXPECTED]

    not_charged: list[str] = []
    if terms.monthly_rent is not None and not rent_seen:
        not_charged.append("Rent")
    if terms.security_deposit is not None and not deposit_seen:
        not_charged.append("Security Deposit")
    not_charged.extend(
        fee.name for fee in terms.recurring_fees if fee.name not in matched_fee_names
    )
    return ChargeAuditReport(
        items=items, unexpected_categories=unexpected, lease_items_not_charged=not_charged
    )


def _classify_charge(
    category: str,
    amounts: list[Decimal],
    terms: LeaseTerms,
    text_lower: str,
) -> tuple[str | None, Decimal | None, ChargeStatus]:
    tokens = _tokens(category)
    if category.strip().lower() in _RENT_ALIASES:
        return "base rent", terms.monthly_rent, _amount_status(terms.monthly_rent, amounts)
    if "deposit" in tokens:
        return (
            "security deposit",
            terms.security_deposit,
            _amount_status(terms.security_deposit, amounts),
        )
    if "late" in tokens and terms.late_fee is not None:
        return "late fee", terms.late_fee, _amount_status(terms.late_fee, amounts)
    for fee in terms.recurring_fees:
        if _names_match(fee.name, category):
            return fee.name, fee.amount, _amount_status(fee.amount, amounts)
    if _mentioned_in_text(tokens, text_lower):
        return "referenced in lease text", None, ChargeStatus.REFERENCED
    return None, None, ChargeStatus.UNEXPECTED


def _amount_status(expected: Decimal | None, amounts: list[Decimal]) -> ChargeStatus:
    if expected is None:
        return ChargeStatus.EXPECTED
    return ChargeStatus.EXPECTED if expected in amounts else ChargeStatus.AMOUNT_MISMATCH


# -- Deposit & late fees --------------------------------------------------------


def check_security_deposit(repo: LedgerRepository, terms: LeaseTerms) -> DepositCheck:
    """Compare the deposit charged in the ledger to the lease deposit."""
    charged, _count, _amounts = _category_totals(repo, lambda c: "deposit" in _tokens(c))
    lease_deposit = terms.security_deposit
    if lease_deposit is None and charged == ZERO:
        status = CompareStatus.UNKNOWN
    elif lease_deposit is None:
        status = CompareStatus.NOT_IN_LEASE
    elif charged == ZERO:
        status = CompareStatus.MISSING_IN_LEDGER
    elif charged == lease_deposit:
        status = CompareStatus.MATCH
    else:
        status = CompareStatus.MISMATCH
    difference = None if lease_deposit is None else charged - lease_deposit
    return DepositCheck(
        lease_deposit=lease_deposit,
        ledger_deposit_charged=charged,
        difference=difference,
        status=status,
    )


def check_late_fees(repo: LedgerRepository, terms: LeaseTerms) -> LateFeeCheck:
    """Compare late fees charged in the ledger to the lease late-fee policy."""
    total, count, amounts = _category_totals(repo, lambda c: "late" in _tokens(c))
    lease_late = terms.late_fee
    if lease_late is None and count == 0:
        status = CompareStatus.UNKNOWN
    elif lease_late is None:
        status = CompareStatus.NOT_IN_LEASE
    elif count == 0:
        status = CompareStatus.MISSING_IN_LEDGER
    elif lease_late in amounts:
        status = CompareStatus.MATCH
    else:
        status = CompareStatus.MISMATCH
    excerpt = terms.evidence["late_fee"].excerpt if "late_fee" in terms.evidence else None
    return LateFeeCheck(
        lease_late_fee=lease_late,
        grace_days=terms.late_fee_grace_days,
        ledger_late_fee_total=total,
        ledger_late_fee_count=count,
        observed_amounts=amounts,
        status=status,
        policy_excerpt=excerpt,
    )


# -- Bundled report -------------------------------------------------------------


def build_report(
    repo: LedgerRepository,
    doc: LeaseDocument,
    *,
    start: date | None = None,
    end: date | None = None,
) -> LeaseLedgerReport:
    """Run every check and assemble a flagged, client-facing context report."""
    rent = check_rent_charges(repo, doc.terms, start=start, end=end)
    audit = audit_charges(repo, doc)
    deposit = check_security_deposit(repo, doc.terms)
    late = check_late_fees(repo, doc.terms)
    return LeaseLedgerReport(
        lease_source=doc.source_name,
        lease_terms=doc.terms,
        rent_check=rent,
        charge_audit=audit,
        deposit_check=deposit,
        late_fee_check=late,
        flags=_build_flags(rent, audit, deposit, late),
    )


def _build_flags(
    rent: RentCheckReport,
    audit: ChargeAuditReport,
    deposit: DepositCheck,
    late: LateFeeCheck,
) -> list[str]:
    flags: list[str] = []
    for period in rent.periods:
        if period.status in {RentStatus.OVERCHARGED, RentStatus.UNDERCHARGED}:
            flags.append(
                f"{period.month}: rent charged {_fmt(period.charged)} vs lease "
                f"{_fmt(period.expected)} ({_fmt(period.difference)})."
            )
        elif period.status == RentStatus.MISSING:
            flags.append(f"{period.month}: no rent charge found.")
    if audit.unexpected_categories:
        flags.append(
            "Charges not found in the lease: " + ", ".join(audit.unexpected_categories) + "."
        )
    for item in audit.items:
        if item.status == ChargeStatus.AMOUNT_MISMATCH:
            flags.append(
                f"'{item.category}' charged {_amounts(item.observed_amounts)} but lease "
                f"specifies {_fmt(item.expected_amount)}."
            )
    if audit.lease_items_not_charged:
        flags.append(
            "Lease items not seen in the ledger: " + ", ".join(audit.lease_items_not_charged) + "."
        )
    if deposit.status == CompareStatus.MISMATCH:
        flags.append(
            f"Security deposit charged {_fmt(deposit.ledger_deposit_charged)} vs lease "
            f"{_fmt(deposit.lease_deposit)}."
        )
    elif deposit.status == CompareStatus.MISSING_IN_LEDGER:
        flags.append(f"Lease deposit {_fmt(deposit.lease_deposit)} not charged in ledger.")
    if late.status == CompareStatus.MISMATCH:
        flags.append(
            f"Late fees charged {_amounts(late.observed_amounts)} but lease late fee is "
            f"{_fmt(late.lease_late_fee)}."
        )
    return flags


# -- Shared helpers -------------------------------------------------------------


def _tokens(name: str) -> set[str]:
    raw = re.findall(r"[a-z0-9]+", name.lower())
    return {tok for tok in raw if tok not in _STOPWORDS}


def _names_match(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    shared = ta & tb
    return bool(shared) and (ta <= tb or tb <= ta or len(shared) >= 2)


def _mentioned_in_text(tokens: set[str], text_lower: str) -> bool:
    return any(len(tok) >= 4 and re.search(rf"\b{re.escape(tok)}\b", text_lower) for tok in tokens)


def _is_rent(category: str) -> bool:
    return category.strip().lower() in _RENT_ALIASES


def _iter_months(start: date, end: date) -> Iterator[str]:
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield f"{year:04d}-{month:02d}"
        month += 1
        if month > 12:
            year, month = year + 1, 1


def _sum_by_month(
    repo: LedgerRepository, flt: TransactionFilter, *, predicate: Callable[[str], bool]
) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for row in repo.transactions_for_stats(flt):
        if not predicate(row.category):
            continue
        key = f"{row.txn_date.year:04d}-{row.txn_date.month:02d}"
        totals[key] = totals.get(key, ZERO) + abs(row.amount)
    return totals


def _aggregate_charges(
    repo: LedgerRepository,
) -> dict[str, tuple[Decimal, int, list[Decimal]]]:
    totals: dict[str, Decimal] = {}
    counts: dict[str, int] = {}
    amounts: dict[str, set[Decimal]] = {}
    for row in repo.transactions_for_stats(TransactionFilter(entry_types=[EntryType.CHARGE])):
        mag = abs(row.amount)
        totals[row.category] = totals.get(row.category, ZERO) + mag
        counts[row.category] = counts.get(row.category, 0) + 1
        amounts.setdefault(row.category, set()).add(mag)
    return {
        category: (totals[category], counts[category], sorted(amounts[category]))
        for category in totals
    }


def _category_totals(
    repo: LedgerRepository, predicate: Callable[[str], bool]
) -> tuple[Decimal, int, list[Decimal]]:
    total = ZERO
    count = 0
    amounts: set[Decimal] = set()
    for row in repo.transactions_for_stats(TransactionFilter(entry_types=[EntryType.CHARGE])):
        if not predicate(row.category):
            continue
        mag = abs(row.amount)
        total += mag
        count += 1
        amounts.add(mag)
    return total, count, sorted(amounts)


def _fmt(value: Decimal | None) -> str:
    from ..money import format_money

    return "unknown" if value is None else format_money(value)


def _amounts(values: list[Decimal]) -> str:
    from ..money import format_money

    return ", ".join(format_money(v) for v in values) if values else "none"
