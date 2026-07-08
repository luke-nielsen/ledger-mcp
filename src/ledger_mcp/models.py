"""Canonical domain models for LedgerMCP.

These Pydantic models form the *canonical ledger model* that every parser
normalises into. Keeping this layer independent of both the parsing formats and
the storage backend is what makes the project extensible: a new parser only has
to emit :class:`RawEntry` values, and the rest of the pipeline is unchanged.
"""

from __future__ import annotations

import enum
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .money import ZERO, quantize_money

__all__ = [
    "SIGN_BY_ENTRY_TYPE",
    "Account",
    "AccountType",
    "EntryType",
    "ImportSummary",
    "RawEntry",
    "Transaction",
    "signed_amount",
]


class EntryType(enum.StrEnum):
    """Normalised kind of a ledger line, independent of source vocabulary."""

    CHARGE = "charge"
    """An amount billed to the ledger owner (increases what they owe)."""

    PAYMENT = "payment"
    """A payment made by the owner (decreases what they owe)."""

    CREDIT = "credit"
    """A credit/concession applied in the owner's favour (decreases balance)."""

    REFUND = "refund"
    """Money returned to the owner (decreases balance)."""

    ADJUSTMENT = "adjustment"
    """A manual correction; treated as increasing the balance by default."""


class AccountType(enum.StrEnum):
    """Standard accounting classification used for financial statements."""

    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


#: Sign applied to an entry's magnitude to obtain its effect on the running
#: balance. Charges increase the balance owed; payments/credits/refunds reduce
#: it. This is the single source of truth for the sign convention.
SIGN_BY_ENTRY_TYPE: dict[EntryType, int] = {
    EntryType.CHARGE: 1,
    EntryType.PAYMENT: -1,
    EntryType.CREDIT: -1,
    EntryType.REFUND: -1,
    EntryType.ADJUSTMENT: 1,
}


def signed_amount(entry_type: EntryType, magnitude: Decimal) -> Decimal:
    """Return ``magnitude`` signed according to :data:`SIGN_BY_ENTRY_TYPE`.

    The magnitude is treated as an absolute value; its incoming sign is ignored
    so that a parser cannot accidentally double-negate a payment.
    """
    return quantize_money(abs(magnitude) * SIGN_BY_ENTRY_TYPE[entry_type])


class RawEntry(BaseModel):
    """A source ledger line after parsing but before classification.

    Parsers are responsible for extracting these fields from their native
    format. ``magnitude`` is always the non-negative amount of the line; the
    canonical signed value is derived later from :attr:`entry_type`.
    """

    model_config = ConfigDict(frozen=True)

    txn_date: date
    entry_type: EntryType
    category: str = Field(min_length=1)
    magnitude: Decimal
    description: str | None = None
    source: str | None = None
    currency: str = "USD"
    external_id: str | None = None
    reported_balance: Decimal | None = None
    raw: dict[str, str] = Field(default_factory=dict)

    @field_validator("magnitude", "reported_balance")
    @classmethod
    def _quantise(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return quantize_money(value)

    @field_validator("category", "currency")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class Account(BaseModel):
    """An account in the chart of accounts."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    type: AccountType
    currency: str = "USD"
    description: str | None = None


class Transaction(BaseModel):
    """A fully normalised, canonical ledger transaction."""

    id: int | None = None
    txn_date: date
    entry_type: EntryType
    category: str
    account: str
    amount: Decimal
    """Signed effect on the running balance (see :func:`signed_amount`)."""
    currency: str = "USD"
    description: str | None = None
    source: str | None = None
    external_id: str | None = None
    reported_balance: Decimal | None = None
    import_batch_id: int | None = None

    @property
    def magnitude(self) -> Decimal:
        """The absolute amount, regardless of direction."""
        return abs(self.amount)

    @field_validator("amount", "reported_balance")
    @classmethod
    def _quantise(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return quantize_money(value)


class ImportSummary(BaseModel):
    """Outcome of an import run."""

    batch_id: int | None
    source_name: str
    parser: str
    transactions_imported: int = 0
    accounts_created: int = 0
    rows_skipped: int = 0
    warnings: list[str] = Field(default_factory=list)
    reconciled: bool | None = None
    """Whether derived running balances matched the source's reported balances."""

    imported_total: Decimal = ZERO
