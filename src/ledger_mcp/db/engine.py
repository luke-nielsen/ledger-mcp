"""Engine and session management.

:class:`Database` is a thin, injectable wrapper around a SQLAlchemy engine and
session factory. Passing one around (rather than reaching for a module-level
global) keeps the code testable and lets a single process talk to several
databases if needed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from ..config import Settings
from .schema import Base

__all__ = ["Database", "create_database"]


class Database:
    """Owns a SQLAlchemy engine and hands out sessions."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def create_all(self) -> None:
        """Create all tables if they do not yet exist."""
        Base.metadata.create_all(self.engine)

    def drop_all(self) -> None:
        """Drop every table (primarily for tests and ``reset``)."""
        Base.metadata.drop_all(self.engine)

    def dispose(self) -> None:
        """Release the engine's connection pool."""
        self.engine.dispose()

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Yield a session wrapped in a commit/rollback transaction."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


def create_database(settings: Settings) -> Database:
    """Build a :class:`Database` from settings and create the schema."""
    is_sqlite = settings.database_url.startswith("sqlite")
    is_memory = settings.database_url in {"sqlite://", "sqlite:///:memory:"}
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    # In-memory needs a shared StaticPool to survive across sessions; for
    # file-backed SQLite, NullPool closes each connection promptly rather than
    # holding it in a pool (avoids lingering, GC-closed connections).
    poolclass = StaticPool if is_memory else NullPool if is_sqlite else None
    engine = create_engine(
        settings.database_url,
        connect_args=connect_args,
        poolclass=poolclass,
        future=True,
    )
    _enable_sqlite_foreign_keys(engine)
    database = Database(engine)
    database.create_all()
    return database


def _enable_sqlite_foreign_keys(engine: Engine) -> None:
    """SQLite disables FK enforcement by default; turn it on per connection."""
    if not engine.url.get_backend_name().startswith("sqlite"):
        return

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
