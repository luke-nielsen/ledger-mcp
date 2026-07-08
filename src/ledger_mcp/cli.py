"""Typer command-line interface for LedgerMCP.

The CLI is a thin shell over :class:`~ledger_mcp.service.LedgerService`: import
data, inspect it, and launch the MCP server.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .__about__ import __version__
from .analytics.models import BalanceSheet, IncomeStatement
from .config import Settings
from .money import format_money
from .parsers import default_registry, parse_date
from .service import LeaseNotFoundError, LedgerService

app = typer.Typer(
    name="ledger-mcp",
    help="Keep an eye on your rent ledger: import it, import your lease, and "
    "cross-examine the two — with deterministic tools served over MCP.",
    no_args_is_help=True,
    add_completion=False,
)

DbOption = Annotated[
    str | None,
    typer.Option("--db", help="SQLite path or URL (defaults to $LEDGER_MCP_DB or ./ledger.db)."),
]


def _service(db: str | None) -> LedgerService:
    return LedgerService.from_settings(Settings.from_env(db_path=db))


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ledger-mcp {__version__}")
        raise typer.Exit


@app.callback()
def main(
    _version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
) -> None:
    """LedgerMCP command-line interface."""


@app.command("import")
def import_cmd(
    path: Annotated[Path, typer.Argument(help="Ledger file to import (.csv, .tsv, .xlsx).")],
    db: DbOption = None,
    parser: Annotated[
        str | None, typer.Option("--parser", help=f"Force a parser: {default_registry.names()}.")
    ] = None,
) -> None:
    """Import a ledger file into the database."""
    if not path.exists():
        typer.secho(f"File not found: {path}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    summary = _service(db).import_file(path, parser_name=parser)
    typer.secho(
        f"Imported {summary.transactions_imported} transactions "
        f"({summary.accounts_created} new accounts) via '{summary.parser}'.",
        fg=typer.colors.GREEN,
    )
    if summary.reconciled is True:
        typer.echo("Reconciliation: derived balance matches source. ✓")
    elif summary.reconciled is False:
        typer.secho(
            "Reconciliation: derived balance does NOT match source.", fg=typer.colors.YELLOW
        )
    for warning in summary.warnings:
        typer.secho(f"  warning: {warning}", fg=typer.colors.YELLOW)


@app.command("serve")
def serve_cmd(db: DbOption = None) -> None:
    """Run the MCP server over stdio."""
    from .mcp import run_stdio

    run_stdio(_service(db))


@app.command("accounts")
def accounts_cmd(db: DbOption = None) -> None:
    """List the chart of accounts."""
    accounts = _service(db).list_accounts()
    if not accounts:
        typer.echo("No accounts. Import a ledger first.")
        return
    width = max(len(a.name) for a in accounts)
    for account in accounts:
        typer.echo(f"{account.name:<{width}}  {account.type.value}")


@app.command("balance")
def balance_cmd(
    db: DbOption = None,
    account: Annotated[str | None, typer.Option("--account", help="Account name.")] = None,
    as_of: Annotated[str | None, typer.Option("--as-of", help="ISO date cutoff.")] = None,
) -> None:
    """Show the balance for an account (or the whole ledger)."""
    result = _service(db).account_balance(
        account=account, as_of=parse_date(as_of) if as_of else None
    )
    label = result.account or "Total ledger"
    typer.echo(f"{label}: {format_money(result.balance)} ({result.transaction_count} txns)")


@app.command("categories")
def categories_cmd(db: DbOption = None) -> None:
    """Summarise spending by category."""
    for summary in _service(db).by_category():
        typer.echo(
            f"{summary.category:<32} spend={format_money(summary.spending):>14} "
            f"net={format_money(summary.net):>14} ({summary.count})"
        )


@app.command("income-statement")
def income_statement_cmd(
    db: DbOption = None,
    start: Annotated[str | None, typer.Option("--start", help="ISO start date.")] = None,
    end: Annotated[str | None, typer.Option("--end", help="ISO end date.")] = None,
) -> None:
    """Print an income statement for a period."""
    statement = _service(db).income_statement(
        start=parse_date(start) if start else None,
        end=parse_date(end) if end else None,
    )
    _print_income_statement(statement)


@app.command("balance-sheet")
def balance_sheet_cmd(
    db: DbOption = None,
    as_of: Annotated[str | None, typer.Option("--as-of", help="ISO date.")] = None,
) -> None:
    """Print a balance sheet as of a date."""
    sheet = _service(db).balance_sheet(as_of=parse_date(as_of) if as_of else None)
    _print_balance_sheet(sheet)


@app.command("import-lease")
def import_lease_cmd(
    path: Annotated[Path, typer.Argument(help="Lease file to import (.pdf or text).")],
    db: DbOption = None,
) -> None:
    """Import and parse a lease document (PDF)."""
    if not path.exists():
        typer.secho(f"File not found: {path}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    summary = _service(db).import_lease(path)
    typer.secho(
        f"Imported lease from {summary.source_name}: extracted {summary.fields_extracted} "
        f"fields and {summary.recurring_fees_found} recurring fees "
        f"({summary.page_count} page(s)).",
        fg=typer.colors.GREEN,
    )
    for warning in summary.warnings:
        typer.secho(f"  warning: {warning}", fg=typer.colors.YELLOW)


def _require_lease_or_exit(action):  # type: ignore[no-untyped-def]
    try:
        return action()
    except LeaseNotFoundError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc


@app.command("lease")
def lease_cmd(db: DbOption = None) -> None:
    """Show the extracted lease terms."""
    terms = _require_lease_or_exit(_service(db).lease_terms)
    typer.secho("LEASE TERMS", bold=True)
    rows = [
        ("Monthly rent", format_money(terms.monthly_rent) if terms.monthly_rent else "—"),
        (
            "Security deposit",
            format_money(terms.security_deposit) if terms.security_deposit else "—",
        ),
        ("Term", f"{terms.lease_start or '—'} to {terms.lease_end or '—'}"),
        ("Rent due day", str(terms.rent_due_day) if terms.rent_due_day else "—"),
        ("Late fee", format_money(terms.late_fee) if terms.late_fee else "—"),
        ("Landlord", terms.landlord_name or "—"),
        ("Tenant(s)", ", ".join(terms.tenant_names) or "—"),
    ]
    for label, value in rows:
        typer.echo(f"  {label:<18} {value}")
    if terms.recurring_fees:
        typer.echo("  Recurring fees:")
        for fee in terms.recurring_fees:
            amount = format_money(fee.amount) if fee.amount else "—"
            typer.echo(f"    - {fee.name}: {amount}/{fee.cadence}")


@app.command("lease-report")
def lease_report_cmd(
    db: DbOption = None,
    start: Annotated[str | None, typer.Option("--start", help="ISO start date.")] = None,
    end: Annotated[str | None, typer.Option("--end", help="ISO end date.")] = None,
) -> None:
    """Cross-examine the ledger against the lease and print the findings."""
    report = _require_lease_or_exit(
        lambda: _service(db).lease_report(
            start=parse_date(start) if start else None,
            end=parse_date(end) if end else None,
        )
    )
    typer.secho("LEASE vs LEDGER", bold=True)
    if not report.flags:
        typer.secho("No discrepancies found. ✓", fg=typer.colors.GREEN)
    else:
        typer.secho("Findings:", fg=typer.colors.YELLOW)
        for flag in report.flags:
            typer.echo(f"  • {flag}")
    typer.echo("\nRent check:")
    for period in report.rent_check.periods:
        typer.echo(
            f"  {period.month}  charged {format_money(period.charged):>12}  "
            f"expected {format_money(period.expected) if period.expected else '—':>12}  "
            f"[{period.status}]"
        )


def _print_income_statement(statement: IncomeStatement) -> None:
    typer.secho("INCOME STATEMENT", bold=True)
    typer.echo("Revenue")
    for item in statement.revenue:
        typer.echo(f"  {item.name:<30} {format_money(item.amount):>14}")
    typer.echo(f"  {'Total revenue':<30} {format_money(statement.total_revenue):>14}")
    typer.echo("Expenses")
    for item in statement.expenses:
        typer.echo(f"  {item.name:<30} {format_money(item.amount):>14}")
    typer.echo(f"  {'Total expenses':<30} {format_money(statement.total_expenses):>14}")
    typer.secho(f"{'Net income':<32} {format_money(statement.net_income):>14}", bold=True)


def _print_balance_sheet(sheet: BalanceSheet) -> None:
    typer.secho("BALANCE SHEET", bold=True)
    for title, items, total in (
        ("Assets", sheet.assets, sheet.total_assets),
        ("Liabilities", sheet.liabilities, sheet.total_liabilities),
        ("Equity", sheet.equity, sheet.total_equity),
    ):
        typer.echo(title)
        for item in items:
            typer.echo(f"  {item.name:<30} {format_money(item.amount):>14}")
        typer.echo(f"  {'Total ' + title.lower():<30} {format_money(total):>14}")
    status = "balanced ✓" if sheet.balanced else "NOT balanced ✗"
    typer.secho(status, fg=typer.colors.GREEN if sheet.balanced else typer.colors.RED)


if __name__ == "__main__":  # pragma: no cover
    app()
