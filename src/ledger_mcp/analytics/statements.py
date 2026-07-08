"""Financial statements: income statement and balance sheet.

Both are computed from the canonical ledger using account *types* so they
generalise to any classification ruleset. See the module docstring of
:mod:`ledger_mcp.classification` for the accounting model this assumes.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..db import LedgerRepository, TransactionFilter
from ..db.schema import TransactionORM
from ..models import AccountType, EntryType
from ..money import ZERO
from .models import BalanceSheet, IncomeStatement, LineItem

__all__ = ["get_balance_sheet", "get_income_statement"]


def _line_items(totals: dict[str, Decimal]) -> list[LineItem]:
    """Sorted, zero-suppressed line items (largest magnitude first)."""
    items = [
        LineItem(name=name, amount=amount) for name, amount in totals.items() if amount != ZERO
    ]
    items.sort(key=lambda item: abs(item.amount), reverse=True)
    return items


def get_income_statement(
    repo: LedgerRepository,
    *,
    start: date | None = None,
    end: date | None = None,
) -> IncomeStatement:
    """Accrual-basis profit & loss between ``start`` and ``end`` (inclusive).

    Revenue is the magnitude posted to INCOME accounts; expenses the magnitude
    posted to EXPENSE accounts. Payments/refunds (liabilities) never appear.
    """
    rows = repo.transactions_for_stats(TransactionFilter(date_from=start, date_to=end))
    revenue: dict[str, Decimal] = defaultdict(lambda: ZERO)
    expenses: dict[str, Decimal] = defaultdict(lambda: ZERO)
    currency = "USD"
    for row in rows:
        currency = row.currency
        account_type = row.account.type
        if account_type == AccountType.INCOME:
            revenue[row.account.name] += abs(row.amount)
        elif account_type == AccountType.EXPENSE:
            expenses[row.account.name] += abs(row.amount)

    total_revenue = sum(revenue.values(), ZERO)
    total_expenses = sum(expenses.values(), ZERO)
    return IncomeStatement(
        period_start=start,
        period_end=end,
        revenue=_line_items(revenue),
        total_revenue=total_revenue,
        expenses=_line_items(expenses),
        total_expenses=total_expenses,
        net_income=total_revenue - total_expenses,
        currency=currency,
    )


def get_balance_sheet(repo: LedgerRepository, *, as_of: date | None = None) -> BalanceSheet:
    """Position statement as of ``as_of`` (defaults to all data).

    Derivation from single-entry data (all figures cumulative through ``as_of``):

    * ``expenses``  = Σ magnitude of EXPENSE postings
    * ``income``    = Σ magnitude of INCOME postings
    * ``payments``  = Σ magnitude of PAYMENT/REFUND postings
    * ``outstanding`` = expenses - income - payments (the current balance owed)
    * ``net_income``  = income - expenses

    which yields Assets ``= -payments``, Liabilities ``= outstanding`` and
    Equity ``= net_income``. Algebraically Assets ≡ Liabilities + Equity, so the
    statement always balances.
    """
    rows = repo.transactions_for_stats(TransactionFilter(date_to=as_of))
    expenses = ZERO
    income = ZERO
    payments = ZERO
    currency = "USD"
    for row in rows:
        currency = row.currency
        payments += _payment_magnitude(row)
        account_type = row.account.type
        if account_type == AccountType.EXPENSE:
            expenses += abs(row.amount)
        elif account_type == AccountType.INCOME:
            income += abs(row.amount)

    outstanding = expenses - income - payments
    net_income = income - expenses

    assets = _line_items({"Cash (net change)": -payments})
    liabilities = _line_items({"Accounts Payable": outstanding})
    equity = _line_items({"Retained Earnings": net_income})

    total_assets = sum((item.amount for item in assets), ZERO)
    total_liabilities = sum((item.amount for item in liabilities), ZERO)
    total_equity = sum((item.amount for item in equity), ZERO)
    return BalanceSheet(
        as_of=as_of,
        assets=assets,
        liabilities=liabilities,
        equity=equity,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        total_equity=total_equity,
        balanced=total_assets == total_liabilities + total_equity,
        currency=currency,
    )


def _payment_magnitude(row: TransactionORM) -> Decimal:
    """Magnitude of a row if it is a payment/refund, else zero."""
    if row.entry_type in {EntryType.PAYMENT, EntryType.REFUND}:
        return abs(row.amount)
    return ZERO
