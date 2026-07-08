"""Persistence for lease documents.

Bridges the Pydantic :class:`LeaseDocument` and the :class:`LeaseORM` row, and
provides selection of the lease that applies to a given date (leases can be
renewed, so more than one may be stored).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.schema import LeaseORM
from .models import LeaseDocument, LeaseTerms

__all__ = ["LeaseRepository", "document_to_orm", "orm_to_document"]


def document_to_orm(doc: LeaseDocument, *, imported_at: date) -> LeaseORM:
    """Build an ORM row from a :class:`LeaseDocument`."""
    return LeaseORM(
        source_name=doc.source_name,
        imported_at=imported_at,
        lease_start=doc.terms.lease_start,
        lease_end=doc.terms.lease_end,
        monthly_rent=doc.terms.monthly_rent,
        terms_json=doc.terms.model_dump(mode="json"),
        text=doc.text,
        page_count=doc.page_count,
    )


def orm_to_document(orm: LeaseORM) -> LeaseDocument:
    """Reconstruct a :class:`LeaseDocument` from an ORM row."""
    return LeaseDocument(
        id=orm.id,
        source_name=orm.source_name,
        terms=LeaseTerms.model_validate(orm.terms_json),
        text=orm.text,
        page_count=orm.page_count,
    )


class LeaseRepository:
    """Read/write access to stored leases for a single session."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, orm: LeaseORM) -> LeaseORM:
        """Insert a lease and flush to obtain its id."""
        self.session.add(orm)
        self.session.flush()
        return orm

    def list(self) -> list[LeaseORM]:
        """All leases, newest-imported first."""
        return list(
            self.session.scalars(
                select(LeaseORM).order_by(LeaseORM.imported_at.desc(), LeaseORM.id.desc())
            ).all()
        )

    def latest(self) -> LeaseORM | None:
        """The most recently imported lease, if any."""
        return self.session.scalars(
            select(LeaseORM).order_by(LeaseORM.imported_at.desc(), LeaseORM.id.desc())
        ).first()

    def for_date(self, as_of: date | None) -> LeaseORM | None:
        """The lease covering ``as_of``; falls back to the latest imported.

        A lease "covers" a date when the date lies within its term (an open end
        counts as ongoing). If none covers the date, the newest lease is used so
        callers still get the most relevant terms.
        """
        leases = self.list()
        if as_of is not None:
            for lease in leases:
                start_ok = lease.lease_start is None or lease.lease_start <= as_of
                end_ok = lease.lease_end is None or as_of <= lease.lease_end
                if start_ok and end_ok:
                    return lease
        return leases[0] if leases else None
