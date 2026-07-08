"""Turn parsed :class:`RawEntry` records into canonical transactions.

Normalisation applies the sign convention (via :func:`signed_amount`) and
attaches each entry to an account resolved by the classification ruleset.
"""

from __future__ import annotations

from dataclasses import dataclass

from .classification import ClassificationRuleset
from .models import Account, RawEntry, Transaction, signed_amount

__all__ = ["NormalizedEntry", "normalize_entries", "normalize_entry"]


@dataclass(slots=True, frozen=True)
class NormalizedEntry:
    """A canonical transaction paired with the account it should post to."""

    transaction: Transaction
    account: Account


def normalize_entry(entry: RawEntry, ruleset: ClassificationRuleset) -> NormalizedEntry:
    """Normalise a single :class:`RawEntry`."""
    account = ruleset.classify(entry)
    transaction = Transaction(
        txn_date=entry.txn_date,
        entry_type=entry.entry_type,
        category=entry.category,
        account=account.name,
        amount=signed_amount(entry.entry_type, entry.magnitude),
        currency=entry.currency,
        description=entry.description,
        source=entry.source,
        external_id=entry.external_id,
        reported_balance=entry.reported_balance,
    )
    return NormalizedEntry(transaction=transaction, account=account)


def normalize_entries(
    entries: list[RawEntry], ruleset: ClassificationRuleset
) -> list[NormalizedEntry]:
    """Normalise a batch of entries, preserving order."""
    return [normalize_entry(entry, ruleset) for entry in entries]
