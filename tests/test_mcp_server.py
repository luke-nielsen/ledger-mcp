"""Integration tests for the MCP server tools.

These drive the real FastMCP server end to end: list tools and invoke them,
asserting on the structured result each returns.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ledger_mcp import LedgerService
from ledger_mcp.mcp.server import build_server

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def server(loaded_service: LedgerService):  # type: ignore[no-untyped-def]
    return build_server(loaded_service)


@pytest.fixture
def lease_server(service: LedgerService):  # type: ignore[no-untyped-def]
    service.import_file(EXAMPLES / "sample_ledger.csv")
    service.import_lease(EXAMPLES / "sample_lease.pdf")
    return build_server(service)


async def _call(server: Any, name: str, args: dict[str, Any]) -> Any:
    _content, structured = await server.call_tool(name, args)
    return structured


@pytest.mark.integration
async def test_all_expected_tools_registered(server: Any) -> None:
    names = {tool.name for tool in await server.list_tools()}
    assert {
        "search_transactions",
        "get_account_balance",
        "sum_transactions",
        "monthly_spending",
        "transactions_by_category",
        "get_income_statement",
        "get_balance_sheet",
        "list_accounts",
    } <= names


@pytest.mark.integration
async def test_get_account_balance_tool(server: Any) -> None:
    result = await _call(server, "get_account_balance", {})
    assert result["balance"] == "0.00"
    assert result["transaction_count"] == 6


@pytest.mark.integration
async def test_search_transactions_tool(server: Any) -> None:
    result = await _call(server, "search_transactions", {"categories": ["Rent"]})
    assert result["count"] == 2
    assert all(t["category"] == "Rent" for t in result["transactions"])


@pytest.mark.integration
async def test_income_statement_tool(server: Any) -> None:
    result = await _call(server, "get_income_statement", {})
    assert result["net_income"] == "-1950.00"


@pytest.mark.integration
async def test_balance_sheet_tool_balances(server: Any) -> None:
    result = await _call(server, "get_balance_sheet", {})
    assert result["balanced"] is True


@pytest.mark.integration
async def test_monthly_spending_tool(server: Any) -> None:
    result = await _call(server, "monthly_spending", {"year": 2026})
    months = {m["month"]: m["total"] for m in result["months"]}
    assert months == {"2026-01": "1050.00", "2026-02": "1000.00"}


@pytest.mark.integration
async def test_entry_type_filter_parsing(server: Any) -> None:
    result = await _call(server, "sum_transactions", {"entry_types": ["payment"]})
    assert result["net"] == "-1950.00"
    assert result["count"] == 2


@pytest.mark.integration
async def test_lease_tools_registered(lease_server: Any) -> None:
    names = {tool.name for tool in await lease_server.list_tools()}
    assert {
        "get_lease_summary",
        "get_lease_text",
        "check_rent_charges",
        "find_unexpected_charges",
        "check_security_deposit",
        "check_late_fees",
        "lease_ledger_report",
    } <= names


@pytest.mark.integration
async def test_lease_ledger_report_tool(lease_server: Any) -> None:
    result = await _call(lease_server, "lease_ledger_report", {})
    assert result["lease_terms"]["monthly_rent"] == "1450.00"
    assert any("late fee" in flag.lower() for flag in result["flags"])


@pytest.mark.integration
async def test_check_rent_charges_tool(lease_server: Any) -> None:
    result = await _call(lease_server, "check_rent_charges", {})
    assert result["discrepancy_count"] == 0
    assert all(p["status"] == "match" for p in result["periods"])


@pytest.mark.integration
async def test_get_lease_text_tool(lease_server: Any) -> None:
    result = await _call(lease_server, "get_lease_text", {"query": "pet"})
    assert "Pet Rent" in result["text"]


@pytest.mark.integration
async def test_lease_tool_without_lease_returns_error(server: Any) -> None:
    # `server` has a ledger but no lease imported.
    result = await _call(server, "get_lease_summary", {})
    assert result["error"] == "no_lease"
