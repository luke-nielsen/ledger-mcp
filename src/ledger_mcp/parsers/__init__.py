"""Pluggable parsers that turn source files into :class:`~ledger_mcp.models.RawEntry`.

Adding support for a new export format (QuickBooks, OFX, QIF, Xero, ...) means
writing one class that implements :class:`Parser` and registering it — nothing
downstream changes.
"""

from .base import Parser, ParseResult, ParserRegistry, default_registry, parse_date
from .csv_parser import CSVParser
from .excel_parser import ExcelLedgerParser

__all__ = [
    "CSVParser",
    "ExcelLedgerParser",
    "ParseResult",
    "Parser",
    "ParserRegistry",
    "default_registry",
    "parse_date",
]
