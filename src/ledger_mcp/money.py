"""Decimal-based money utilities.

All monetary values in LedgerMCP are represented as :class:`decimal.Decimal` to
guarantee deterministic, loss-free arithmetic. This module centralises parsing
from the messy strings found in real-world exports (``"$1,234.56"``,
``"(45.00)"``, ``"1.234,56"`` etc.) and consistent quantisation/formatting.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

__all__ = [
    "CENTS",
    "ZERO",
    "format_money",
    "parse_money",
    "quantize_money",
]

#: Canonical quantum for currency amounts (two decimal places).
CENTS = Decimal("0.01")

#: Convenience zero, already quantised.
ZERO = Decimal("0.00")

# Characters that are noise around/inside a numeric money string.
_CURRENCY_SYMBOLS = re.compile(r"[^\d,.\-()]")
_TRAILING_MINUS = re.compile(r"^(?P<num>[\d,.]+)-$")


class MoneyParseError(ValueError):
    """Raised when a string cannot be interpreted as a monetary amount."""


def parse_money(value: str | int | float | Decimal | None) -> Decimal:
    """Parse a monetary value into a quantised :class:`Decimal`.

    Handles currency symbols, thousands separators, parentheses or a trailing
    minus for negatives, and both ``.`` and ``,`` decimal conventions.

    Args:
        value: The raw value to parse. ``None``/empty string parse to ``0.00``.

    Returns:
        The amount as a Decimal quantised to cents.

    Raises:
        MoneyParseError: If the value cannot be interpreted as a number.
    """
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return quantize_money(value)
    if isinstance(value, (int, float)):
        return quantize_money(Decimal(str(value)))

    text = value.strip()
    if not text:
        return ZERO

    negative = False
    # Parentheses denote negative amounts in accounting exports: (45.00)
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    # Strip currency symbols / stray letters, keep digits and separators.
    text = _CURRENCY_SYMBOLS.sub("", text).strip()

    trailing = _TRAILING_MINUS.match(text)
    if trailing:
        negative = True
        text = trailing.group("num")
    if text.startswith("-"):
        negative = True
        text = text[1:]

    text = _normalise_separators(text)

    if not text:
        return ZERO
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - defensive
        raise MoneyParseError(f"Cannot parse money value: {value!r}") from exc

    if negative:
        amount = -amount
    return quantize_money(amount)


def _normalise_separators(text: str) -> str:
    """Collapse thousands/decimal separators into a canonical ``.`` form."""
    has_comma = "," in text
    has_dot = "." in text
    if has_comma and has_dot:
        # The right-most separator is the decimal point.
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif has_comma:
        # A lone comma: treat as decimal only when it looks like ``,dd``.
        if re.fullmatch(r"\d+,\d{1,2}", text):
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
    return text


def quantize_money(amount: Decimal) -> Decimal:
    """Round a Decimal to cents using banker-friendly half-up rounding."""
    return amount.quantize(CENTS, rounding=ROUND_HALF_UP)


def format_money(amount: Decimal, *, currency: str = "USD", symbol: str = "$") -> str:
    """Render an amount for human display, e.g. ``-$1,234.56``.

    Args:
        amount: The amount to format.
        currency: ISO 4217 currency code (unused for symbol lookup here, but
            carried for future locale-aware formatting).
        symbol: Currency symbol to prefix.
    """
    quantised = quantize_money(amount)
    sign = "-" if quantised < 0 else ""
    magnitude = abs(quantised)
    return f"{sign}{symbol}{magnitude:,.2f}"
