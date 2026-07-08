"""PDF text extraction for leases.

Kept deliberately small and swappable: it turns a PDF into plain text (per page
and joined). Scanned/image-only leases have no text layer and cannot be read
without OCR, which is out of scope — that case is surfaced as an explicit error.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

__all__ = ["LeaseTextExtractionError", "extract_pdf_text"]


class LeaseTextExtractionError(RuntimeError):
    """Raised when a PDF yields no extractable text (e.g. a scanned image)."""


def extract_pdf_text(path: Path) -> tuple[str, list[str]]:
    """Extract text from a PDF.

    Returns:
        A ``(full_text, pages)`` tuple, where ``pages`` is the per-page text.

    Raises:
        LeaseTextExtractionError: If no text could be extracted at all.
    """
    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    full_text = "\n".join(pages).strip()
    if not full_text:
        raise LeaseTextExtractionError(
            f"No extractable text in {path.name!r}. It may be a scanned image; "
            "OCR is required and not supported."
        )
    return full_text, pages
