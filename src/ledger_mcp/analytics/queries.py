"""Core transaction analytics.

Every aggregate is computed in Python with :class:`~decimal.Decimal` so results
are exact and deterministic regardless of the storage backend.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..db import LedgerRepository, TransactionFilter
from ..db.schema import TransactionORM
from ..models import Transaction
from ..money import ZERO
from .models import AccountBalance, CategorySummary, MonthlySpending, SumResult

__all__ = [
    "get_account_balance",
    "monthly_spending",
    "orm_to_transaction",
    "search_transactions",
    "sum_transactions",
    "transactions_by_category",
]


def orm_to_transaction(orm: TransactionORM) -> Transaction:
    """Map a stored row to the canonical :class:`Transaction` model."""
    return Transaction(
        id=orm.id,
        txn_date=orm.txn_date,
        entry_type=orm.entry_type,
        category=orm.category,
        account=orm.account.name,
        amount=orm.amount,
        currency=orm.currency,
        description=orm.description,
        source=orm.source,
        external_id=orm.external_id,
        reported_balance=orm.reported_balance,
        import_batch_id=orm.import_batch_id,
    )


def search_transactions(repo: LedgerRepository, flt: TransactionFilter) -> list[Transaction]:
    """Return transactions matching ``flt`` (paginated, newest-first by default)."""
    return [orm_to_transaction(orm) for orm in repo.list_transactions(flt)]


def sum_transactions(repo: LedgerRepository, flt: TransactionFilter) -> SumResult:
    """Sum a filtered set of transactions, split into inflow/outflow."""
    rows = repo.transactions_for_stats(flt)
    net = ZERO
    inflow = ZERO
    outflow = ZERO
    currency = "USD"
    for row in rows:
        net += row.amount
        if row.amount >= ZERO:
            outflow += row.amount
        else:
            inflow += -row.amount
        currency = row.currency
    return SumResult(net=net, inflow=inflow, outflow=outflow, count=len(rows), currency=currency)


def get_account_balance(
    repo: LedgerRepository,
    *,
    account: str | None = None,
    as_of: date | None = None,
) -> AccountBalance:
    """Compute the running balance for one account, or the whole ledger.

    The balance is the signed sum of every matching transaction up to ``as_of``.
    A positive whole-ledger balance means an amount is owed.
    """
    flt = TransactionFilter(account=account, date_to=as_of)
    rows = repo.transactions_for_stats(flt)
    balance = sum((row.amount for row in rows), ZERO)
    currency = rows[0].currency if rows else "USD"
    return AccountBalance(
        account=account,
        balance=balance,
        transaction_count=len(rows),
        as_of=as_of,
        currency=currency,
    )


def monthly_spending(
    repo: LedgerRepository,
    *,
    year: int | None = None,
    category: str | None = None,
) -> list[MonthlySpending]:
    """Spending (balance-increasing entries) grouped by calendar month.

    Args:
        year: Restrict to a single year, or ``None`` for all data.
        category: Restrict to a single category.
    """
    flt = TransactionFilter(
        date_from=date(year, 1, 1) if year else None,
        date_to=date(year, 12, 31) if year else None,
        categories=[category] if category else [],
    )
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    counts: dict[str, int] = defaultdict(int)
    for row in repo.transactions_for_stats(flt):
        if row.amount <= ZERO:  # only outflows count as spending
            continue
        key = f"{row.txn_date.year:04d}-{row.txn_date.month:02d}"
        totals[key] += row.amount
        counts[key] += 1
    return [
        MonthlySpending(month=month, total=totals[month], count=counts[month])
        for month in sorted(totals)
    ]


def transactions_by_category(
    repo: LedgerRepository, flt: TransactionFilter | None = None
) -> list[CategorySummary]:
    """Summarise activity per category, ordered by spending descending."""
    rows = repo.transactions_for_stats(flt or TransactionFilter())
    net: dict[str, Decimal] = defaultdict(lambda: ZERO)
    spending: dict[str, Decimal] = defaultdict(lambda: ZERO)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        net[row.category] += row.amount
        if row.amount > ZERO:
            spending[row.category] += row.amount
        counts[row.category] += 1
    summaries = [
        CategorySummary(
            category=category,
            net=net[category],
            spending=spending[category],
            count=counts[category],
        )
        for category in net
    ]
    summaries.sort(key=lambda item: (item.spending, item.net), reverse=True)
    return summaries
