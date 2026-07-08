"""High-level application service.

:class:`LedgerService` is the single entry point the MCP server and CLI both
depend on. It owns session lifecycle so callers work exclusively with detached,
serialisable Pydantic results and never touch SQLAlchemy directly.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from . import ingest
from .analytics import (
    AccountBalance,
    BalanceSheet,
    CategorySummary,
    IncomeStatement,
    MonthlySpending,
    SumResult,
    get_account_balance,
    get_balance_sheet,
    get_income_statement,
    monthly_spending,
    search_transactions,
    sum_transactions,
    transactions_by_category,
)
from .classification import ClassificationRuleset
from .config import Settings
from .db import Database, LedgerRepository, TransactionFilter, create_database
from .lease import importer as lease_importer
from .lease import review as lease_review
from .lease.models import LeaseDocument, LeaseImportSummary, LeaseTerms
from .lease.review import (
    ChargeAuditReport,
    DepositCheck,
    LateFeeCheck,
    LeaseLedgerReport,
    RentCheckReport,
)
from .lease.store import LeaseRepository, orm_to_document
from .models import Account, AccountType, EntryType, ImportSummary, Transaction

__all__ = ["LeaseNotFoundError", "LedgerService"]


class LeaseNotFoundError(RuntimeError):
    """Raised when a lease operation is attempted but no lease is stored."""


class LedgerService:
    """Application-level operations over a ledger database."""

    def __init__(self, database: Database, *, ruleset: ClassificationRuleset | None = None) -> None:
        self.database = database
        self.ruleset = ruleset or ClassificationRuleset()

    @classmethod
    def from_settings(
        cls, settings: Settings, *, ruleset: ClassificationRuleset | None = None
    ) -> LedgerService:
        """Construct a service (and its database) from settings."""
        return cls(create_database(settings), ruleset=ruleset)

    # -- Import -------------------------------------------------------------

    def import_file(self, path: str | Path, *, parser_name: str | None = None) -> ImportSummary:
        """Import a ledger file, returning a summary of what happened."""
        return ingest.import_file(
            path,
            database=self.database,
            parser_name=parser_name,
            ruleset=self.ruleset,
        )

    # -- Metadata -----------------------------------------------------------

    def list_accounts(self) -> list[Account]:
        """Return the chart of accounts."""
        with self.database.session() as session:
            repo = LedgerRepository(session)
            return [
                Account(
                    name=orm.name,
                    type=AccountType(orm.type),
                    currency=orm.currency,
                    description=orm.description,
                )
                for orm in repo.list_accounts()
            ]

    def count_transactions(self) -> int:
        """Total stored transactions."""
        with self.database.session() as session:
            return LedgerRepository(session).count_transactions()

    # -- Analytics ----------------------------------------------------------

    def search(self, flt: TransactionFilter) -> list[Transaction]:
        """Search transactions with a filter."""
        with self.database.session() as session:
            return search_transactions(LedgerRepository(session), flt)

    def sum(self, flt: TransactionFilter) -> SumResult:
        """Aggregate a filtered set of transactions."""
        with self.database.session() as session:
            return sum_transactions(LedgerRepository(session), flt)

    def account_balance(
        self, *, account: str | None = None, as_of: date | None = None
    ) -> AccountBalance:
        """Running balance for an account or the whole ledger."""
        with self.database.session() as session:
            return get_account_balance(LedgerRepository(session), account=account, as_of=as_of)

    def monthly_spending(
        self, *, year: int | None = None, category: str | None = None
    ) -> list[MonthlySpending]:
        """Spending grouped by month."""
        with self.database.session() as session:
            return monthly_spending(LedgerRepository(session), year=year, category=category)

    def by_category(self, flt: TransactionFilter | None = None) -> list[CategorySummary]:
        """Per-category summary."""
        with self.database.session() as session:
            return transactions_by_category(LedgerRepository(session), flt)

    def income_statement(
        self, *, start: date | None = None, end: date | None = None
    ) -> IncomeStatement:
        """Accrual-basis income statement for a period."""
        with self.database.session() as session:
            return get_income_statement(LedgerRepository(session), start=start, end=end)

    def balance_sheet(self, *, as_of: date | None = None) -> BalanceSheet:
        """Balance sheet as of a date."""
        with self.database.session() as session:
            return get_balance_sheet(LedgerRepository(session), as_of=as_of)

    # -- Lease --------------------------------------------------------------

    def import_lease(self, path: str | Path) -> LeaseImportSummary:
        """Import and heuristically parse a lease document (PDF or text)."""
        return lease_importer.import_lease(path, database=self.database)

    def has_lease(self) -> bool:
        """Whether any lease has been imported."""
        with self.database.session() as session:
            return LeaseRepository(session).latest() is not None

    def get_lease(self, *, as_of: date | None = None) -> LeaseDocument:
        """Return the lease covering ``as_of`` (or the latest imported)."""
        return self._load_lease(as_of=as_of)

    def lease_terms(self, *, as_of: date | None = None) -> LeaseTerms:
        """Return just the extracted terms of the applicable lease."""
        return self._load_lease(as_of=as_of).terms

    def lease_text(
        self, *, query: str | None = None, context_lines: int = 2, as_of: date | None = None
    ) -> str:
        """Return the raw lease text, or lines matching ``query`` with context.

        Exposing the source text lets a client read anything the heuristic
        extractor missed (pet policies, subletting rules, etc.).
        """
        doc = self._load_lease(as_of=as_of)
        if not query:
            return doc.text
        lines = doc.text.splitlines()
        needle = query.lower()
        keep: set[int] = set()
        for index, line in enumerate(lines):
            if needle in line.lower():
                keep.update(
                    range(max(0, index - context_lines), min(len(lines), index + context_lines + 1))
                )
        if not keep:
            return f"No lines matching {query!r} in the lease."
        return "\n".join(lines[i] for i in sorted(keep))

    def check_rent(self, *, start: date | None = None, end: date | None = None) -> RentCheckReport:
        """Cross-check each month's rent charges against the lease."""
        with self.database.session() as session:
            doc = self._require_lease(session)
            return lease_review.check_rent_charges(
                LedgerRepository(session), doc.terms, start=start, end=end
            )

    def audit_charges(self, *, as_of: date | None = None) -> ChargeAuditReport:
        """Classify every ledger charge category against the lease."""
        with self.database.session() as session:
            doc = self._require_lease(session, as_of=as_of)
            return lease_review.audit_charges(LedgerRepository(session), doc)

    def check_deposit(self, *, as_of: date | None = None) -> DepositCheck:
        """Compare the deposit charged in the ledger to the lease deposit."""
        with self.database.session() as session:
            doc = self._require_lease(session, as_of=as_of)
            return lease_review.check_security_deposit(LedgerRepository(session), doc.terms)

    def check_late_fees(self, *, as_of: date | None = None) -> LateFeeCheck:
        """Compare late fees charged to the lease late-fee policy."""
        with self.database.session() as session:
            doc = self._require_lease(session, as_of=as_of)
            return lease_review.check_late_fees(LedgerRepository(session), doc.terms)

    def lease_report(
        self, *, start: date | None = None, end: date | None = None
    ) -> LeaseLedgerReport:
        """Run every lease-vs-ledger check and return a flagged context report."""
        with self.database.session() as session:
            doc = self._require_lease(session)
            return lease_review.build_report(LedgerRepository(session), doc, start=start, end=end)

    def _load_lease(self, *, as_of: date | None = None) -> LeaseDocument:
        with self.database.session() as session:
            return self._require_lease(session, as_of=as_of)

    @staticmethod
    def _require_lease(session, *, as_of: date | None = None) -> LeaseDocument:  # type: ignore[no-untyped-def]
        orm = LeaseRepository(session).for_date(as_of)
        if orm is None:
            raise LeaseNotFoundError("No lease imported. Import one with import_lease().")
        return orm_to_document(orm)

    # -- Filter helper ------------------------------------------------------

    @staticmethod
    def build_filter(
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        categories: list[str] | None = None,
        entry_types: list[EntryType] | None = None,
        account: str | None = None,
        source: str | None = None,
        text: str | None = None,
        min_amount: Decimal | None = None,
        max_amount: Decimal | None = None,
        by_magnitude: bool = False,
        limit: int | None = None,
        offset: int = 0,
        newest_first: bool = True,
    ) -> TransactionFilter:
        """Convenience constructor mirroring :class:`TransactionFilter`."""
        return TransactionFilter(
            date_from=date_from,
            date_to=date_to,
            categories=categories or [],
            entry_types=entry_types or [],
            account=account,
            source=source,
            text=text,
            min_amount=min_amount,
            max_amount=max_amount,
            by_magnitude=by_magnitude,
            limit=limit,
            offset=offset,
            newest_first=newest_first,
        )
