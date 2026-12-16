from decimal import Decimal
from fractions import Fraction

import pytest

from patronbook.money import (
    ParseError,
    apportion,
    cents_to_decimal_str,
    format_bp,
    format_cents,
    parse_cents,
    parse_hours,
    parse_percent_bp,
    round_half_up,
)


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("1234.56", 123456),
        ("$1,234.56", 123456),
        (" 12 ", 1200),
        ("(12.50)", -1250),
        ("-0.01", -1),
        ("12.50-", -1250),
        ("", 0),
        (None, 0),
        (7, 700),
        (Decimal("3.10"), 310),
        (Decimal("-3.1"), -310),
        ("0.10", 10),
        ("1.500", 150),
    ],
)
def test_parse_cents(raw, cents):
    assert parse_cents(raw) == cents


@pytest.mark.parametrize("raw", ["abc", "1.234", "1.2.3", "12,34.5x"])
def test_parse_cents_rejects(raw):
    with pytest.raises(ParseError):
        parse_cents(raw)


def test_parse_cents_blank_required():
    with pytest.raises(ParseError):
        parse_cents("", allow_blank=False)


@pytest.mark.parametrize(
    ("raw", "hours"),
    [
        ("38.5", Decimal("38.50")),
        ("1,040.25", Decimal("1040.25")),
        ("38:30", Decimal("38.50")),
        ("0:20", Decimal("0.33")),
        ("", Decimal("0.00")),
        (None, Decimal("0.00")),
        (Decimal("4"), Decimal("4.00")),
        ("(2)", Decimal("-2.00")),
    ],
)
def test_parse_hours(raw, hours):
    assert parse_hours(raw) == hours


def test_parse_hours_rejects():
    with pytest.raises(ParseError):
        parse_hours("lots")


@pytest.mark.parametrize(("raw", "bp"), [("20", 2000), ("20%", 2000), ("12.5", 1250), (60, 6000)])
def test_parse_percent(raw, bp):
    assert parse_percent_bp(raw) == bp


@pytest.mark.parametrize("raw", ["x", "12.345"])
def test_parse_percent_rejects(raw):
    with pytest.raises(ParseError):
        parse_percent_bp(raw)


def test_formatting():
    assert format_cents(123456) == "$1,234.56"
    assert format_cents(-5) == "−$0.05"
    assert format_cents(0, blank_zero=True) == "–"
    assert format_cents(None) == ""
    assert cents_to_decimal_str(-123456) == "-1234.56"
    assert format_bp(2000) == "20%"
    assert format_bp(1250) == "12.5%"
    assert format_bp(1250, places=2) == "12.50%"
    assert format_bp(None) == ""


def test_round_half_up():
    assert round_half_up(Fraction(5, 2)) == 3
    assert round_half_up(Fraction(-5, 2)) == -3
    assert round_half_up(Fraction(7, 3)) == 2


def test_apportion_adds_up_exactly():
    assert apportion(100, [1, 1, 1]) == [34, 33, 33]
    assert apportion(-100, [1, 1, 1]) == [-34, -33, -33]
    assert sum(apportion(1_000_003, [Fraction(1, 7), Fraction(2, 7), Fraction(4, 7)])) == 1_000_003
    assert apportion(0, [1, 2]) == [0, 0]
    assert apportion(5, []) == []
    with pytest.raises(ValueError):
        apportion(5, [0, 0])
