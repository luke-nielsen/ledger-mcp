"""Tests for Decimal money parsing and formatting."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ledger_mcp.money import MoneyParseError, format_money, parse_money, quantize_money


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("$1,234.56", "1234.56"),
        ("1595.00", "1595.00"),
        ("$1,595.00", "1595.00"),
        ("(45.00)", "-45.00"),
        ("-45", "-45.00"),
        ("45.00-", "-45.00"),
        ("", "0.00"),
        ("  $ 8.73 ", "8.73"),
        ("1.234,56", "1234.56"),  # European convention
        ("2,50", "2.50"),  # comma decimal
        ("1,000", "1000.00"),  # comma thousands
        (Decimal("3.1"), "3.10"),
        (10, "10.00"),
        (2.5, "2.50"),
        (None, "0.00"),
    ],
)
def test_parse_money(raw: object, expected: str) -> None:
    assert parse_money(raw) == Decimal(expected)  # type: ignore[arg-type]


def test_parse_money_invalid() -> None:
    with pytest.raises(MoneyParseError):
        parse_money("not-a-number")


def test_quantize_half_up() -> None:
    assert quantize_money(Decimal("1.005")) == Decimal("1.01")
    assert quantize_money(Decimal("1.004")) == Decimal("1.00")


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("1234.5"), "$1,234.50"),
        (Decimal("-45"), "-$45.00"),
        (Decimal("0"), "$0.00"),
    ],
)
def test_format_money(amount: Decimal, expected: str) -> None:
    assert format_money(amount) == expected


def test_parse_is_exact_not_float() -> None:
    # 0.1 + 0.2 must be exactly 0.30, which floats cannot guarantee.
    assert parse_money("0.1") + parse_money("0.2") == Decimal("0.30")
