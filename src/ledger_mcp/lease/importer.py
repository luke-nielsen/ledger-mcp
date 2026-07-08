"""The lease import pipeline: read text -> extract terms -> persist."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ..db import Database
from .extract import extract_lease_terms
from .models import LeaseDocument, LeaseImportSummary
from .pdf import extract_pdf_text
from .store import LeaseRepository, document_to_orm

__all__ = ["import_lease", "read_lease_text"]

_TEXT_SUFFIXES = {".txt", ".md", ".text"}


def read_lease_text(path: Path) -> tuple[str, list[str]]:
    """Read lease text from a PDF (via pypdf) or a plain-text file."""
    if path.suffix.lower() in _TEXT_SUFFIXES:
        text = path.read_text(encoding="utf-8")
        return text, [text]
    return extract_pdf_text(path)


def import_lease(
    path: str | Path, *, database: Database, today: date | None = None
) -> LeaseImportSummary:
    """Import a lease document end to end.

    Args:
        path: Lease file (``.pdf`` or a plain-text file).
        database: Target database.
        today: Import date (injectable for deterministic tests).
    """
    file_path = Path(path)
    text, pages = read_lease_text(file_path)
    terms = extract_lease_terms(text, pages)
    document = LeaseDocument(
        source_name=file_path.name,
        terms=terms,
        text=text,
        page_count=len(pages),
    )

    warnings: list[str] = []
    if terms.monthly_rent is None:
        warnings.append("could not extract monthly rent; use get_lease_text to read it")
    if terms.lease_start is None or terms.lease_end is None:
        warnings.append("could not extract full lease term dates")
    if terms.security_deposit is None or terms.late_fee is None:
        warnings.append(
            "deposit and/or late-fee terms were not auto-extracted "
            "(common for flattened form leases); read them with get_lease_text"
        )

    with database.session() as session:
        repo = LeaseRepository(session)
        orm = repo.add(document_to_orm(document, imported_at=today or date.today()))
        return LeaseImportSummary(
            lease_id=orm.id,
            source_name=document.source_name,
            page_count=document.page_count,
            fields_extracted=len(terms.evidence),
            recurring_fees_found=len(terms.recurring_fees),
            warnings=warnings,
        )
