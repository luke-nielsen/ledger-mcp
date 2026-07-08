"""SQLAlchemy ORM schema for the canonical ledger.

Money is stored as an :class:`~sqlalchemy.Integer` count of minor units (cents)
via :class:`MoneyAmount`. Integer storage keeps Decimal precision loss-free
*and* lets SQL do numeric range filters and ordering correctly — neither of
which is possible if amounts are stored as TEXT (lexicographic) or as SQLite's
native floating-point numeric affinity (lossy).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from ..models import AccountType, EntryType
from ..money import CENTS, quantize_money

__all__ = [
    "AccountORM",
    "Base",
    "ImportBatchORM",
    "LeaseORM",
    "MoneyAmount",
    "TransactionORM",
]


class MoneyAmount(TypeDecorator[Decimal]):
    """Store a :class:`~decimal.Decimal` as an integer number of cents.

    Assumes two-decimal-place (cents) currencies, which LedgerMCP quantises to
    everywhere. The stored integer is directly comparable in SQL.
    """

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: object) -> int | None:
        if value is None:
            return None
        return int(quantize_money(value) * 100)

    def process_result_value(self, value: int | None, dialect: object) -> Decimal | None:
        if value is None:
            return None
        return (Decimal(value) / 100).quantize(CENTS)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class ImportBatchORM(Base):
    """A single import run, for provenance and idempotent re-imports."""

    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(512))
    parser: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[date] = mapped_column(Date)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True, default=None)

    transactions: Mapped[list[TransactionORM]] = relationship(
        back_populates="import_batch", cascade="all, delete-orphan"
    )


class AccountORM(Base):
    """An account in the chart of accounts."""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    type: Mapped[AccountType] = mapped_column(String(16))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    description: Mapped[str | None] = mapped_column(String(512), default=None)

    transactions: Mapped[list[TransactionORM]] = relationship(back_populates="account")


class TransactionORM(Base):
    """A canonical ledger transaction."""

    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("external_id", name="uq_transactions_external_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    entry_type: Mapped[EntryType] = mapped_column(String(16), index=True)
    category: Mapped[str] = mapped_column(String(255), index=True)
    amount: Mapped[Decimal] = mapped_column(MoneyAmount)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    description: Mapped[str | None] = mapped_column(String(1024), default=None)
    source: Mapped[str | None] = mapped_column(String(255), default=None)
    external_id: Mapped[str | None] = mapped_column(String(255), default=None)
    reported_balance: Mapped[Decimal | None] = mapped_column(MoneyAmount, default=None)

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id"), default=None, index=True
    )

    account: Mapped[AccountORM] = relationship(back_populates="transactions")
    import_batch: Mapped[ImportBatchORM | None] = relationship(back_populates="transactions")


class LeaseORM(Base):
    """A parsed lease document: extracted terms plus the retained source text.

    ``terms_json`` stores the full :class:`~ledger_mcp.lease.models.LeaseTerms`
    (including evidence); the promoted columns exist only to select the lease
    covering a given date without deserialising every row.
    """

    __tablename__ = "leases"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(512))
    imported_at: Mapped[date] = mapped_column(Date)
    lease_start: Mapped[date | None] = mapped_column(Date, default=None, index=True)
    lease_end: Mapped[date | None] = mapped_column(Date, default=None, index=True)
    monthly_rent: Mapped[Decimal | None] = mapped_column(MoneyAmount, default=None)
    terms_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    text: Mapped[str] = mapped_column(Text, default="")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
