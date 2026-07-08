"""Tests for analytics queries and statements against a known ledger."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ledger_mcp import LedgerService


def test_total_balance_nets_to_zero(loaded_service: LedgerService) -> None:
    result = loaded_service.account_balance()
    assert result.balance == Decimal("0.00")
    assert result.transaction_count == 6


def test_account_balance_for_expense(loaded_service: LedgerService) -> None:
    result = loaded_service.account_balance(account="Rent")
    assert result.balance == Decimal("2000.00")
    assert result.transaction_count == 2


def test_account_balance_as_of(loaded_service: LedgerService) -> None:
    # Only the January activity: 1000 + 50 - 100 - 950 = 0.00
    result = loaded_service.account_balance(as_of=date(2026, 1, 31))
    assert result.balance == Decimal("0.00")
    assert result.transaction_count == 4


def test_sum_splits_inflow_outflow(loaded_service: LedgerService) -> None:
    result = loaded_service.sum(loaded_service.build_filter())
    assert result.net == Decimal("0.00")
    assert result.outflow == Decimal("2050.00")  # charges
    assert result.inflow == Decimal("2050.00")  # payments + credit
    assert result.count == 6


def test_monthly_spending(loaded_service: LedgerService) -> None:
    months = {m.month: m.total for m in loaded_service.monthly_spending()}
    assert months == {"2026-01": Decimal("1050.00"), "2026-02": Decimal("1000.00")}


def test_by_category_ranked_by_spend(loaded_service: LedgerService) -> None:
    summaries = loaded_service.by_category()
    by_name = {s.category: s for s in summaries}
    assert summaries[0].category == "Rent"  # highest spend first
    assert by_name["Rent"].spending == Decimal("2000.00")
    assert by_name["Concession"].net == Decimal("-100.00")
    assert by_name["Concession"].spending == Decimal("0.00")
    assert by_name["eCheck"].net == Decimal("-1950.00")


def test_income_statement(loaded_service: LedgerService) -> None:
    stmt = loaded_service.income_statement()
    assert stmt.total_revenue == Decimal("100.00")
    assert stmt.total_expenses == Decimal("2050.00")
    assert stmt.net_income == Decimal("-1950.00")
    assert {item.name for item in stmt.expenses} == {"Rent", "Fee"}


def test_income_statement_period_filter(loaded_service: LedgerService) -> None:
    stmt = loaded_service.income_statement(start=date(2026, 2, 1), end=date(2026, 2, 28))
    assert stmt.total_expenses == Decimal("1000.00")
    assert stmt.total_revenue == Decimal("0.00")


def test_balance_sheet_balances(loaded_service: LedgerService) -> None:
    sheet = loaded_service.balance_sheet()
    assert sheet.total_assets == Decimal("-1950.00")
    assert sheet.total_liabilities == Decimal("0.00")
    assert sheet.total_equity == Decimal("-1950.00")
    assert sheet.balanced
    assert sheet.total_assets == sheet.total_liabilities + sheet.total_equity


def test_search_newest_first_and_filter(loaded_service: LedgerService) -> None:
    txns = loaded_service.search(loaded_service.build_filter(categories=["Rent"]))
    assert len(txns) == 2
    assert txns[0].txn_date == date(2026, 2, 5)


def test_json_serialisation_is_lossless(loaded_service: LedgerService) -> None:
    payload = loaded_service.balance_sheet().model_dump(mode="json")
    # Decimals serialise as strings, preserving exactness.
    assert payload["total_assets"] == "-1950.00"
