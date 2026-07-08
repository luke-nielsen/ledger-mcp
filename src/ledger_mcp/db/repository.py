"""Data-access layer: all SQL lives here.

The repository is a unit-of-work bound to a single :class:`~sqlalchemy.orm.Session`.
It exposes intention-revealing query methods so that the analytics and MCP
layers never build SQL themselves — keeping storage concerns swappable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ..models import Account, EntryType, Transaction
from .schema import AccountORM, ImportBatchORM, TransactionORM

__all__ = ["LedgerRepository", "TransactionFilter"]


@dataclass(slots=True)
class TransactionFilter:
    """Declarative filter for querying transactions.

    All fields are optional and combined with AND semantics. Amount bounds are
    compared against the *signed* amount unless :attr:`by_magnitude` is set.
    """

    date_from: date | None = None
    date_to: date | None = None
    categories: list[str] = field(default_factory=list)
    entry_types: list[EntryType] = field(default_factory=list)
    account: str | None = None
    source: str | None = None
    text: str | None = None
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    by_magnitude: bool = False
    limit: int | None = None
    offset: int = 0
    newest_first: bool = True


class LedgerRepository:
    """Read/write access to the ledger for a single session."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # -- Write operations ---------------------------------------------------

    def create_batch(
        self,
        *,
        source_name: str,
        parser: str,
        created_at: date,
        content_hash: str | None = None,
    ) -> ImportBatchORM:
        """Record a new import batch and flush to obtain its id."""
        batch = ImportBatchORM(
            source_name=source_name,
            parser=parser,
            created_at=created_at,
            content_hash=content_hash,
        )
        self.session.add(batch)
        self.session.flush()
        return batch

    def find_batch_by_hash(self, content_hash: str) -> ImportBatchORM | None:
        """Return a prior batch with the same content hash, if any."""
        return self.session.scalars(
            select(ImportBatchORM).where(ImportBatchORM.content_hash == content_hash)
        ).first()

    def get_or_create_account(self, account: Account) -> AccountORM:
        """Fetch an account by name, creating it if absent."""
        existing = self.session.scalars(
            select(AccountORM).where(AccountORM.name == account.name)
        ).first()
        if existing is not None:
            return existing
        orm = AccountORM(
            name=account.name,
            type=account.type,
            currency=account.currency,
            description=account.description,
        )
        self.session.add(orm)
        self.session.flush()
        return orm

    def add_transaction(
        self, txn: Transaction, *, account_id: int, batch_id: int | None
    ) -> TransactionORM:
        """Insert a canonical transaction."""
        orm = TransactionORM(
            txn_date=txn.txn_date,
            entry_type=txn.entry_type,
            category=txn.category,
            amount=txn.amount,
            currency=txn.currency,
            description=txn.description,
            source=txn.source,
            external_id=txn.external_id,
            reported_balance=txn.reported_balance,
            account_id=account_id,
            import_batch_id=batch_id,
        )
        self.session.add(orm)
        return orm

    def external_ids_present(self, external_ids: list[str]) -> set[str]:
        """Return the subset of ``external_ids`` already stored."""
        if not external_ids:
            return set()
        rows = self.session.scalars(
            select(TransactionORM.external_id).where(TransactionORM.external_id.in_(external_ids))
        ).all()
        return {row for row in rows if row is not None}

    # -- Read operations ----------------------------------------------------

    def list_accounts(self) -> list[AccountORM]:
        """All accounts ordered by name."""
        return list(self.session.scalars(select(AccountORM).order_by(AccountORM.name)).all())

    def get_account(self, name: str) -> AccountORM | None:
        """Fetch a single account by exact name."""
        return self.session.scalars(select(AccountORM).where(AccountORM.name == name)).first()

    def count_transactions(self) -> int:
        """Total number of stored transactions."""
        return self.session.scalar(select(func.count()).select_from(TransactionORM)) or 0

    def list_transactions(self, flt: TransactionFilter) -> list[TransactionORM]:
        """Return transactions matching ``flt``."""
        stmt = self._apply_filter(select(TransactionORM), flt)
        order = (
            TransactionORM.txn_date.desc() if flt.newest_first else TransactionORM.txn_date.asc()
        )
        stmt = stmt.order_by(
            order, TransactionORM.id.desc() if flt.newest_first else TransactionORM.id.asc()
        )
        if flt.offset:
            stmt = stmt.offset(flt.offset)
        if flt.limit is not None:
            stmt = stmt.limit(flt.limit)
        return list(self.session.scalars(stmt).all())

    def date_bounds(self) -> tuple[date | None, date | None]:
        """Earliest and latest transaction dates, or ``(None, None)`` if empty."""
        row = self.session.execute(
            select(func.min(TransactionORM.txn_date), func.max(TransactionORM.txn_date))
        ).one()
        return row[0], row[1]

    def transactions_for_stats(self, flt: TransactionFilter) -> list[TransactionORM]:
        """Return all matching transactions ignoring pagination (for aggregates)."""
        stats_filter = TransactionFilter(
            date_from=flt.date_from,
            date_to=flt.date_to,
            categories=flt.categories,
            entry_types=flt.entry_types,
            account=flt.account,
            source=flt.source,
            text=flt.text,
            min_amount=flt.min_amount,
            max_amount=flt.max_amount,
            by_magnitude=flt.by_magnitude,
        )
        stmt = self._apply_filter(select(TransactionORM), stats_filter)
        return list(self.session.scalars(stmt).all())

    def _apply_filter(
        self, stmt: Select[tuple[TransactionORM]], flt: TransactionFilter
    ) -> Select[tuple[TransactionORM]]:
        if flt.date_from is not None:
            stmt = stmt.where(TransactionORM.txn_date >= flt.date_from)
        if flt.date_to is not None:
            stmt = stmt.where(TransactionORM.txn_date <= flt.date_to)
        if flt.categories:
            stmt = stmt.where(TransactionORM.category.in_(flt.categories))
        if flt.entry_types:
            stmt = stmt.where(TransactionORM.entry_type.in_(flt.entry_types))
        if flt.source is not None:
            stmt = stmt.where(TransactionORM.source == flt.source)
        if flt.account is not None:
            stmt = stmt.join(AccountORM).where(AccountORM.name == flt.account)
        if flt.text:
            like = f"%{flt.text.lower()}%"
            stmt = stmt.where(
                func.lower(TransactionORM.category).like(like)
                | func.lower(func.coalesce(TransactionORM.description, "")).like(like)
            )
        # Amount comparisons run against integer minor units in SQL. For the
        # signed case we compare the type-decorated column against a Decimal
        # (SQLAlchemy converts it to cents). For the magnitude case ``func.abs``
        # yields a plain integer expression, so we compare against int cents.
        if flt.by_magnitude:
            col = func.abs(TransactionORM.amount)
            if flt.min_amount is not None:
                stmt = stmt.where(col >= int(flt.min_amount * 100))
            if flt.max_amount is not None:
                stmt = stmt.where(col <= int(flt.max_amount * 100))
        else:
            if flt.min_amount is not None:
                stmt = stmt.where(TransactionORM.amount >= flt.min_amount)
            if flt.max_amount is not None:
                stmt = stmt.where(TransactionORM.amount <= flt.max_amount)
        return stmt
