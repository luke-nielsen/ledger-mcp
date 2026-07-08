"""LedgerMCP — ingest financial ledgers and serve deterministic MCP tools.

Public API surface for programmatic use::

    from ledger_mcp import LedgerService, Settings, create_database

    service = LedgerService.from_settings(Settings.from_env())
    service.import_file("ledger.csv")
    print(service.balance_sheet())
"""

from __future__ import annotations

from .__about__ import __version__
from .classification import ClassificationRuleset
from .config import Settings
from .db import Database, create_database
from .models import (
    Account,
    AccountType,
    EntryType,
    ImportSummary,
    RawEntry,
    Transaction,
)
from .service import LedgerService

__all__ = [
    "Account",
    "AccountType",
    "ClassificationRuleset",
    "Database",
    "EntryType",
    "ImportSummary",
    "LedgerService",
    "RawEntry",
    "Settings",
    "Transaction",
    "__version__",
    "create_database",
]
