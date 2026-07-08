"""Canonical models for lease documents and their extracted terms.

Because lease extraction from free-form PDFs is inherently uncertain, every
extracted value carries :class:`Evidence`: a confidence level, the verbatim text
it was read from, and the page it appeared on. Clients can therefore trust the
deterministic *comparisons* built on these terms while still being able to
verify any individual value against the source.
"""

from __future__ import annotations

import enum
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from ..money import quantize_money

__all__ = [
    "Confidence",
    "Evidence",
    "LeaseDocument",
    "LeaseFee",
    "LeaseImportSummary",
    "LeaseTerms",
]


class Confidence(enum.StrEnum):
    """How much to trust an extracted value."""

    HIGH = "high"
    """Read from an explicitly labelled field (e.g. "security deposit of $X")."""

    MEDIUM = "medium"
    """Matched a common pattern, but with some ambiguity."""

    LOW = "low"
    """A loose/fallback match; the client should verify against the text."""


class Evidence(BaseModel):
    """Provenance for a single extracted value."""

    confidence: Confidence
    excerpt: str
    """The verbatim snippet the value was extracted from."""
    page: int | None = None


class LeaseFee(BaseModel):
    """A recurring fee named in the lease (beyond base rent)."""

    name: str
    amount: Decimal | None = None
    cadence: str | None = "monthly"
    evidence: Evidence | None = None

    @field_validator("amount")
    @classmethod
    def _quantise(cls, value: Decimal | None) -> Decimal | None:
        return None if value is None else quantize_money(value)


class LeaseTerms(BaseModel):
    """Structured terms extracted from a lease.

    Every field is optional: a real lease may omit any of them, and extraction
    may fail to find some. ``evidence`` maps a field name to its provenance.
    """

    monthly_rent: Decimal | None = None
    security_deposit: Decimal | None = None
    lease_start: date | None = None
    lease_end: date | None = None
    rent_due_day: int | None = None
    late_fee: Decimal | None = None
    late_fee_grace_days: int | None = None
    recurring_fees: list[LeaseFee] = Field(default_factory=list)
    tenant_names: list[str] = Field(default_factory=list)
    landlord_name: str | None = None
    property_address: str | None = None
    evidence: dict[str, Evidence] = Field(default_factory=dict)

    @field_validator("monthly_rent", "security_deposit", "late_fee")
    @classmethod
    def _quantise(cls, value: Decimal | None) -> Decimal | None:
        return None if value is None else quantize_money(value)


class LeaseDocument(BaseModel):
    """A stored lease: its extracted terms plus the retained source text."""

    id: int | None = None
    source_name: str
    terms: LeaseTerms
    text: str
    """Full extracted text, retained so clients can read the lease directly."""
    page_count: int = 0

    @property
    def covers(self) -> tuple[date | None, date | None]:
        """The lease's effective (start, end) dates, if known."""
        return self.terms.lease_start, self.terms.lease_end


class LeaseImportSummary(BaseModel):
    """Outcome of importing a lease."""

    lease_id: int | None
    source_name: str
    page_count: int
    fields_extracted: int
    recurring_fees_found: int
    warnings: list[str] = Field(default_factory=list)
