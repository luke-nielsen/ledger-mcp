"""Tests for the repository query layer (filters, pagination)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from ledger_mcp.db import Database, LedgerRepository, TransactionFilter
from ledger_mcp.ingest import import_entries
from ledger_mcp.models import EntryType, RawEntry


@pytest.fixture
def repo_db(database: Database, sample_entries: list[RawEntry]) -> Database:
    import_entries(sample_entries, database=database)
    return database


def test_count_and_accounts(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        assert repo.count_transactions() == 6
        names = {a.name for a in repo.list_accounts()}
        assert {"Rent", "Fee", "Concession", "Accounts Payable"} <= names


def test_filter_by_category(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        rows = repo.list_transactions(TransactionFilter(categories=["Rent"]))
        assert len(rows) == 2
        # Newest first by default.
        assert rows[0].txn_date == date(2026, 2, 5)


def test_filter_by_entry_type_and_source(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        rows = repo.list_transactions(
            TransactionFilter(entry_types=[EntryType.PAYMENT], source="You")
        )
        assert len(rows) == 2
        assert all(r.entry_type == EntryType.PAYMENT for r in rows)


def test_filter_amount_range_signed(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        # Only positive (charge) amounts >= 1000.
        rows = repo.list_transactions(TransactionFilter(min_amount=Decimal("1000")))
        assert {r.category for r in rows} == {"Rent"}
        assert len(rows) == 2


def test_filter_amount_range_by_magnitude(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        rows = repo.list_transactions(
            TransactionFilter(min_amount=Decimal("900"), by_magnitude=True)
        )
        # Rent (1000 x2) and both payments (950, 1000) by magnitude.
        assert len(rows) == 4


def test_filter_text_search(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        rows = repo.list_transactions(TransactionFilter(text="concession"))
        assert len(rows) == 1
        assert rows[0].category == "Concession"


def test_pagination(repo_db: Database) -> None:
    with repo_db.session() as session:
        repo = LedgerRepository(session)
        page1 = repo.list_transactions(TransactionFilter(limit=2, offset=0))
        page2 = repo.list_transactions(TransactionFilter(limit=2, offset=2))
        assert len(page1) == 2
        assert len(page2) == 2
        assert {r.id for r in page1}.isdisjoint({r.id for r in page2})


def test_amount_precision_roundtrip(database: Database) -> None:
    entry = RawEntry(
        txn_date=date(2026, 1, 1),
        entry_type=EntryType.CHARGE,
        category="Odd",
        magnitude=Decimal("8.73"),
    )
    import_entries([entry], database=database)
    with database.session() as session:
        rows = LedgerRepository(session).list_transactions(TransactionFilter())
        assert rows[0].amount == Decimal("8.73")
