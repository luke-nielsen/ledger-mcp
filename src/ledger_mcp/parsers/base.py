"""Parser protocol, shared helpers and a registry for format discovery."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from ..models import EntryType, RawEntry

__all__ = [
    "ParseResult",
    "Parser",
    "ParserRegistry",
    "default_registry",
    "parse_date",
    "parse_entry_type",
]

# Date formats seen across common ledger exports, tried in order.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
)

# Source vocabulary -> canonical entry type. Keys are lower-cased prefixes.
_ENTRY_TYPE_ALIASES = {
    "charge": EntryType.CHARGE,
    "debit": EntryType.CHARGE,
    "bill": EntryType.CHARGE,
    "fee": EntryType.CHARGE,
    "payment": EntryType.PAYMENT,
    "pmt": EntryType.PAYMENT,
    "credit": EntryType.CREDIT,
    "concession": EntryType.CREDIT,
    "discount": EntryType.CREDIT,
    "refund": EntryType.REFUND,
    "adjustment": EntryType.ADJUSTMENT,
    "adj": EntryType.ADJUSTMENT,
}


class ParseError(ValueError):
    """Raised when a source file cannot be parsed into ledger entries."""


def parse_date(value: str | date | datetime) -> date:
    """Parse a date from any of the :data:`_DATE_FORMATS`.

    Raises:
        ParseError: If no known format matches.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ParseError(f"Unrecognised date format: {value!r}")


def parse_entry_type(token: str) -> EntryType:
    """Map a source keyword to an :class:`EntryType` (defaults to CHARGE)."""
    key = token.strip().lower()
    for alias, entry_type in _ENTRY_TYPE_ALIASES.items():
        if key.startswith(alias):
            return entry_type
    return EntryType.CHARGE


class ParseResult:
    """The entries parsed from a source, plus provenance metadata."""

    def __init__(
        self,
        *,
        entries: list[RawEntry],
        source_name: str,
        parser: str,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self.entries = entries
        self.source_name = source_name
        self.parser = parser
        self.metadata = metadata or {}

    def __len__(self) -> int:
        return len(self.entries)


@runtime_checkable
class Parser(Protocol):
    """Turns a source file into canonical :class:`RawEntry` records."""

    name: str

    def can_parse(self, path: Path) -> bool:
        """Whether this parser recognises the file at ``path``."""
        ...

    def parse(self, path: Path) -> ParseResult:
        """Parse ``path`` into a :class:`ParseResult`."""
        ...


class ParserRegistry:
    """Holds available parsers and selects one for a given file."""

    def __init__(self) -> None:
        self._parsers: dict[str, Parser] = {}

    def register(self, parser: Parser) -> Parser:
        """Register ``parser`` under its ``name`` (returns it for decorator use)."""
        self._parsers[parser.name] = parser
        return parser

    def get(self, name: str) -> Parser:
        """Fetch a parser by name."""
        try:
            return self._parsers[name]
        except KeyError:
            raise ParseError(
                f"No parser named {name!r}. Available: {sorted(self._parsers)}"
            ) from None

    def names(self) -> list[str]:
        """Registered parser names, sorted."""
        return sorted(self._parsers)

    def for_file(self, path: Path) -> Parser:
        """Auto-select the first parser that recognises ``path``."""
        for parser in self._parsers.values():
            if parser.can_parse(path):
                return parser
        raise ParseError(f"No registered parser can read {path.name!r}. Available: {self.names()}")


#: Process-wide default registry populated by the parser modules.
default_registry = ParserRegistry()
