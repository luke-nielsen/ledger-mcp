"""Runtime configuration for LedgerMCP.

Configuration is intentionally tiny and environment-driven so the server, CLI
and tests can all share the same resolution logic.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

__all__ = ["DEFAULT_DB_FILENAME", "Settings"]

DEFAULT_DB_FILENAME = "ledger.db"
_ENV_DB_PATH = "LEDGER_MCP_DB"


@dataclass(frozen=True, slots=True)
class Settings:
    """Resolved settings for a LedgerMCP process."""

    database_url: str

    @classmethod
    def from_env(cls, *, db_path: str | os.PathLike[str] | None = None) -> Settings:
        """Build settings from an explicit path, the environment, or the default.

        Precedence: explicit ``db_path`` argument, then ``LEDGER_MCP_DB``, then
        ``./ledger.db`` in the current working directory.
        """
        raw = db_path or os.environ.get(_ENV_DB_PATH) or DEFAULT_DB_FILENAME
        return cls(database_url=_to_sqlite_url(raw))

    @classmethod
    def in_memory(cls) -> Settings:
        """Settings backed by a shared in-memory SQLite database (tests)."""
        return cls(database_url="sqlite://")


def _to_sqlite_url(raw: str | os.PathLike[str]) -> str:
    """Coerce a path or URL into a SQLAlchemy SQLite URL."""
    text = str(raw)
    if "://" in text:
        return text
    path = Path(text).expanduser().resolve()
    return f"sqlite:///{path}"
