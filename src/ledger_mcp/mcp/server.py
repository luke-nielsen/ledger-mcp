"""FastMCP server wiring the analytics layer to MCP tools.

The tools are thin: they parse primitive MCP arguments (ISO date strings,
numbers) into domain types, delegate to :class:`~ledger_mcp.service.LedgerService`,
and return JSON-safe dictionaries. All financial logic lives behind the service,
so the tools are trivial to test and the numbers are always Decimal-exact.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from mcp.server.fastmcp import FastMCP

from ..config import Settings
from ..models import EntryType
from ..parsers import parse_date
from ..service import LeaseNotFoundError, LedgerService

__all__ = ["build_server", "run_stdio"]

_INSTRUCTIONS = (
    "LedgerMCP helps renters keep an eye on their property ledger and cross-examine "
    "it against their lease. It exposes deterministic tools over a normalized ledger "
    "plus the tenant's lease: prefer these tools over doing arithmetic yourself, as "
    "every amount is computed in exact decimal. Dates are ISO 8601 (YYYY-MM-DD); "
    "amounts are decimal strings; a positive ledger balance means money is owed. "
    "To answer questions like 'am I being overcharged?' or 'is this fee in my lease?', "
    "use the lease tools (lease_ledger_report, check_rent_charges, find_unexpected_charges, "
    "get_lease_text). Lease terms are extracted heuristically with a confidence level, so "
    "when a value looks off, read the source with get_lease_text before concluding."
)


def _to_date(value: str | None) -> date | None:
    return parse_date(value) if value else None


def _to_decimal(value: float | str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:  # pragma: no cover - defensive
        raise ValueError(f"Invalid amount: {value!r}") from exc


def _to_entry_types(values: list[str] | None) -> list[EntryType]:
    return [EntryType(v.strip().lower()) for v in values] if values else []


def build_server(service: LedgerService | None = None) -> FastMCP:
    """Create a configured :class:`FastMCP` server.

    Args:
        service: Injected service (used by tests). When omitted a service is
            built from environment settings (``LEDGER_MCP_DB``).
    """
    ledger = service or LedgerService.from_settings(Settings.from_env())
    mcp = FastMCP("LedgerMCP", instructions=_INSTRUCTIONS)

    @mcp.tool()
    def search_transactions(
        date_from: str | None = None,
        date_to: str | None = None,
        categories: list[str] | None = None,
        entry_types: list[str] | None = None,
        account: str | None = None,
        source: str | None = None,
        text: str | None = None,
        min_amount: float | str | None = None,
        max_amount: float | str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Search ledger transactions with flexible filters.

        Filters combine with AND. `entry_types` accepts charge/payment/credit/
        refund/adjustment. Amount bounds apply to the signed amount. Returns the
        matching transactions (newest first) and a count.
        """
        flt = ledger.build_filter(
            date_from=_to_date(date_from),
            date_to=_to_date(date_to),
            categories=categories,
            entry_types=_to_entry_types(entry_types),
            account=account,
            source=source,
            text=text,
            min_amount=_to_decimal(min_amount),
            max_amount=_to_decimal(max_amount),
            limit=limit,
        )
        results = ledger.search(flt)
        return {
            "count": len(results),
            "transactions": [t.model_dump(mode="json") for t in results],
        }

    @mcp.tool()
    def get_account_balance(account: str | None = None, as_of: str | None = None) -> dict[str, Any]:
        """Get the running balance for an account, or the whole ledger.

        Omit `account` for the overall outstanding balance. `as_of` (YYYY-MM-DD)
        limits to transactions on or before that date.
        """
        result = ledger.account_balance(account=account, as_of=_to_date(as_of))
        return result.model_dump(mode="json")

    @mcp.tool()
    def sum_transactions(
        date_from: str | None = None,
        date_to: str | None = None,
        categories: list[str] | None = None,
        entry_types: list[str] | None = None,
        account: str | None = None,
        source: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        """Sum a filtered set of transactions.

        Returns `net` (signed total), `outflow` (charges) and `inflow`
        (payments/credits) magnitudes, and a count.
        """
        flt = ledger.build_filter(
            date_from=_to_date(date_from),
            date_to=_to_date(date_to),
            categories=categories,
            entry_types=_to_entry_types(entry_types),
            account=account,
            source=source,
            text=text,
        )
        return ledger.sum(flt).model_dump(mode="json")

    @mcp.tool()
    def monthly_spending(year: int | None = None, category: str | None = None) -> dict[str, Any]:
        """Total spending (charges/expenses) per calendar month.

        Optionally restrict to a `year` and/or `category`.
        """
        results = ledger.monthly_spending(year=year, category=category)
        return {"months": [m.model_dump(mode="json") for m in results]}

    @mcp.tool()
    def transactions_by_category(
        date_from: str | None = None,
        date_to: str | None = None,
        entry_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """Summarise activity per category, ordered by spending descending."""
        flt = ledger.build_filter(
            date_from=_to_date(date_from),
            date_to=_to_date(date_to),
            entry_types=_to_entry_types(entry_types),
        )
        results = ledger.by_category(flt)
        return {"categories": [c.model_dump(mode="json") for c in results]}

    @mcp.tool()
    def get_income_statement(start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """Accrual-basis income statement (profit & loss) for a period.

        `start`/`end` are inclusive ISO dates; omit for all data.
        """
        result = ledger.income_statement(start=_to_date(start), end=_to_date(end))
        return result.model_dump(mode="json")

    @mcp.tool()
    def get_balance_sheet(as_of: str | None = None) -> dict[str, Any]:
        """Balance sheet (assets, liabilities, equity) as of a date."""
        return ledger.balance_sheet(as_of=_to_date(as_of)).model_dump(mode="json")

    @mcp.tool()
    def list_accounts() -> dict[str, Any]:
        """List the chart of accounts with each account's type."""
        accounts = ledger.list_accounts()
        return {"accounts": [a.model_dump(mode="json") for a in accounts]}

    # -- Lease cross-examination tools --------------------------------------

    def _no_lease() -> dict[str, Any]:
        return {"error": "no_lease", "message": "No lease imported. Ask the user to import one."}

    @mcp.tool()
    def get_lease_summary() -> dict[str, Any]:
        """Get the lease terms extracted from the tenant's lease.

        Returns rent, deposit, term dates, due day, late-fee policy, recurring
        fees and parties — each with a confidence level and the source excerpt it
        was read from. Low-confidence values should be verified with get_lease_text.
        """
        try:
            return ledger.lease_terms().model_dump(mode="json")
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def get_lease_text(query: str | None = None) -> dict[str, Any]:
        """Read the raw lease text, or only the lines matching `query` (with context).

        Use this to answer questions the structured terms don't cover (pet rules,
        subletting, maintenance) or to verify an extracted value against the source.
        """
        try:
            return {"text": ledger.lease_text(query=query)}
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def check_rent_charges(start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """Compare each month's rent charges in the ledger to the lease's monthly rent.

        Flags months that are overcharged, undercharged or missing a rent charge.
        """
        try:
            return ledger.check_rent(start=_to_date(start), end=_to_date(end)).model_dump(
                mode="json"
            )
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def find_unexpected_charges() -> dict[str, Any]:
        """Audit every ledger charge category against the lease.

        Classifies each category as expected (rent/deposit/named fee), referenced
        (mentioned in the lease text), amount_mismatch, or unexpected (not found in
        the lease at all), and lists lease items never charged.
        """
        try:
            return ledger.audit_charges().model_dump(mode="json")
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def check_security_deposit() -> dict[str, Any]:
        """Compare the security deposit charged in the ledger to the lease deposit."""
        try:
            return ledger.check_deposit().model_dump(mode="json")
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def check_late_fees() -> dict[str, Any]:
        """Compare late fees charged in the ledger to the lease late-fee policy."""
        try:
            return ledger.check_late_fees().model_dump(mode="json")
        except LeaseNotFoundError:
            return _no_lease()

    @mcp.tool()
    def lease_ledger_report(start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """Full lease-vs-ledger cross-examination in one call.

        Bundles the lease terms, rent check, charge audit, deposit and late-fee
        checks, plus a `flags` list of human-readable findings to relay to the user.
        Start here for open-ended questions like 'is my ledger consistent with my lease?'.
        """
        try:
            return ledger.lease_report(start=_to_date(start), end=_to_date(end)).model_dump(
                mode="json"
            )
        except LeaseNotFoundError:
            return _no_lease()

    return mcp


def run_stdio(service: LedgerService | None = None) -> None:
    """Run the MCP server over stdio (the default MCP transport)."""
    build_server(service).run()
