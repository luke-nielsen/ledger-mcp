"""Result models returned by the analytics functions.

These are the stable, serialisable shapes the MCP tools and CLI expose. Money is
kept as :class:`~decimal.Decimal`; callers that need JSON use
``model_dump(mode="json")`` which renders Decimals as strings and dates as ISO
strings — no precision is lost in transit.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from ..money import ZERO

__all__ = [
    "AccountBalance",
    "BalanceSheet",
    "CategorySummary",
    "IncomeStatement",
    "LineItem",
    "MonthlySpending",
    "SumResult",
]


class SumResult(BaseModel):
    """Aggregate of a filtered set of transactions."""

    net: Decimal = ZERO
    """Signed total (charges positive, payments/credits negative)."""
    inflow: Decimal = ZERO
    """Sum of magnitudes that reduce the balance (payments, credits, refunds)."""
    outflow: Decimal = ZERO
    """Sum of magnitudes that increase the balance (charges, adjustments)."""
    count: int = 0
    currency: str = "USD"


class AccountBalance(BaseModel):
    """Running balance for an account (or the whole ledger)."""

    account: str | None
    balance: Decimal
    transaction_count: int
    as_of: date | None = None
    currency: str = "USD"


class MonthlySpending(BaseModel):
    """Spending (charges/expenses) within a single calendar month."""

    month: str  # YYYY-MM
    total: Decimal
    count: int


class CategorySummary(BaseModel):
    """Aggregated activity for a single category."""

    category: str
    net: Decimal
    """Signed total across the category."""
    spending: Decimal
    """Magnitude of balance-increasing entries (expenses) only."""
    count: int


class LineItem(BaseModel):
    """A named amount on a financial statement."""

    name: str
    amount: Decimal


class IncomeStatement(BaseModel):
    """Accrual-basis profit & loss over a period."""

    period_start: date | None
    period_end: date | None
    revenue: list[LineItem]
    total_revenue: Decimal
    expenses: list[LineItem]
    total_expenses: Decimal
    net_income: Decimal
    currency: str = "USD"


class BalanceSheet(BaseModel):
    """Position statement as of a date.

    Derived from a single-entry source: ``Cash`` is a synthesised plug equal to
    the negative of cumulative payments, which guarantees the sheet balances
    (Assets = Liabilities + Equity). See ``get_balance_sheet`` for the derivation.
    """

    as_of: date | None
    assets: list[LineItem]
    liabilities: list[LineItem]
    equity: list[LineItem]
    total_assets: Decimal
    total_liabilities: Decimal
    total_equity: Decimal
    balanced: bool
    currency: str = "USD"
