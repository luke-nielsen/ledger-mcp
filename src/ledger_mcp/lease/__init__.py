"""Lease ingestion and lease-vs-ledger cross-examination.

Renters can import their lease (typically a PDF); LedgerMCP heuristically
extracts the key terms (rent, deposit, dates, fees, late-fee policy) while also
retaining the full text, so MCP clients can both use deterministic checks and
read the lease directly for anything the heuristics miss.
"""

from .extract import extract_lease_terms
from .models import (
    Confidence,
    Evidence,
    LeaseDocument,
    LeaseFee,
    LeaseImportSummary,
    LeaseTerms,
)
from .pdf import LeaseTextExtractionError, extract_pdf_text

__all__ = [
    "Confidence",
    "Evidence",
    "LeaseDocument",
    "LeaseFee",
    "LeaseImportSummary",
    "LeaseTerms",
    "LeaseTextExtractionError",
    "extract_lease_terms",
    "extract_pdf_text",
]
