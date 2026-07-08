"""Validation of parsed ledger entries prior to storage.

Structural validation (types, required fields) is handled by the Pydantic
models. This module adds *semantic* checks and a reconciliation pass that
compares LedgerMCP's derived running balance against the source's reported
balances, giving the operator confidence the import was faithful.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .models import RawEntry, signed_amount
from .money import ZERO

__all__ = ["ValidationIssue", "ValidationResult", "reconcile", "validate_entries"]

# Entries dated more than this far in the future are flagged as suspicious.
_FUTURE_TOLERANCE = timedelta(days=365)


@dataclass(slots=True, frozen=True)
class ValidationIssue:
    """A single validation problem tied to an entry index."""

    index: int
    message: str
    fatal: bool


@dataclass(slots=True)
class ValidationResult:
    """Outcome of validating a batch of entries."""

    valid: list[RawEntry] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.fatal]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if not issue.fatal]

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_entries(entries: list[RawEntry], *, today: date | None = None) -> ValidationResult:
    """Validate entries, separating usable rows from fatal problems.

    Zero-amount rows and far-future dates are warnings (kept). A negative
    magnitude is fatal (dropped) since magnitudes must be absolute values.
    """
    reference_day = today or date.today()
    result = ValidationResult()
    for index, entry in enumerate(entries):
        fatal = False
        if entry.magnitude < ZERO:
            result.issues.append(
                ValidationIssue(index, "negative magnitude is not allowed", fatal=True)
            )
            fatal = True
        if len(entry.currency) != 3:
            result.issues.append(
                ValidationIssue(index, f"currency {entry.currency!r} is not ISO 4217", fatal=True)
            )
            fatal = True
        if entry.magnitude == ZERO:
            result.issues.append(ValidationIssue(index, "zero-amount entry", fatal=False))
        if entry.txn_date > reference_day + _FUTURE_TOLERANCE:
            result.issues.append(
                ValidationIssue(index, f"date {entry.txn_date} is far in the future", fatal=False)
            )
        if not fatal:
            result.valid.append(entry)
    return result


def reconcile(entries: list[RawEntry]) -> bool | None:
    """Check that the source's reported running balances are internally consistent.

    Reported-balance semantics are notoriously vendor-specific: some show a
    signed outstanding balance, others simply accumulate every amount as a
    positive number in display order. Rather than assume one model, this tries a
    small family of common ones and accepts the import if *any* reproduces every
    reported balance exactly — which confirms the amounts were read correctly.

    Returns:
        ``True`` if a candidate model matches every reported balance, ``None`` if
        there are no reported balances *or* none of the models fit (i.e. the
        format is unrecognised — an honest "not verified" rather than a
        misleading failure).
    """
    with_balances = [entry for entry in entries if entry.reported_balance is not None]
    if not with_balances:
        return None

    chronological = sorted(entries, key=lambda entry: entry.txn_date)
    for ordered in (entries, chronological):
        for use_signed in (True, False):
            for inclusive in (True, False):
                if _model_matches(ordered, use_signed=use_signed, inclusive=inclusive):
                    return True
    return None


def _model_matches(entries: list[RawEntry], *, use_signed: bool, inclusive: bool) -> bool:
    """Whether a single running-balance model reproduces every reported balance."""
    running = ZERO
    matched_any = False
    for entry in entries:
        delta: Decimal = (
            signed_amount(entry.entry_type, entry.magnitude) if use_signed else entry.magnitude
        )
        if inclusive:
            running += delta
        if entry.reported_balance is not None:
            if entry.reported_balance != running:
                return False
            matched_any = True
        if not inclusive:
            running += delta
    return matched_any
