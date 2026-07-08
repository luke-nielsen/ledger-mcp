"""Shared fixtures.

A small, fully-known ledger is loaded so analytics assertions can use exact
expected figures rather than re-deriving them from the code under test.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from ledger_mcp import LedgerService
from ledger_mcp.config import Settings
from ledger_mcp.db import Database, create_database
from ledger_mcp.models import EntryType, RawEntry


def _entry(
    day: date,
    entry_type: EntryType,
    category: str,
    magnitude: str,
    *,
    source: str | None = None,
    balance: str | None = None,
) -> RawEntry:
    return RawEntry(
        txn_date=day,
        entry_type=entry_type,
        category=category,
        magnitude=Decimal(magnitude),
        source=source,
        reported_balance=Decimal(balance) if balance is not None else None,
    )


@pytest.fixture
def sample_entries() -> list[RawEntry]:
    """A tiny two-month ledger that nets to a zero balance.

    Known aggregates:
      * Rent expense magnitude = 2000, expenses total = 2050, income = 100
      * payments magnitude = 1950, net income = -1950, outstanding = 0
    """
    return [
        _entry(date(2026, 1, 5), EntryType.CHARGE, "Rent", "1000.00", source="Property"),
        _entry(date(2026, 1, 5), EntryType.CHARGE, "Fee", "50.00", source="Property"),
        _entry(date(2026, 1, 6), EntryType.CREDIT, "Concession", "100.00", source="Property"),
        _entry(date(2026, 1, 10), EntryType.PAYMENT, "eCheck", "950.00", source="You"),
        _entry(date(2026, 2, 5), EntryType.CHARGE, "Rent", "1000.00", source="Property"),
        _entry(date(2026, 2, 10), EntryType.PAYMENT, "eCheck", "1000.00", source="You"),
    ]


@pytest.fixture
def database() -> Iterator[Database]:
    """An isolated in-memory database with the schema created."""
    db = create_database(Settings.in_memory())
    yield db
    db.dispose()


@pytest.fixture
def service(database: Database) -> LedgerService:
    """An empty service backed by the in-memory database."""
    return LedgerService(database)


@pytest.fixture
def loaded_service(service: LedgerService, sample_entries: list[RawEntry]) -> LedgerService:
    """A service preloaded with :func:`sample_entries`."""
    from ledger_mcp.ingest import import_entries

    import_entries(sample_entries, database=service.database)
    return service
