"""Money, percentage and hours helpers.

Patronbook never stores money as a float. Amounts are integer cents, percentages are
integer basis points (1% = 100 bp) and hours are ``Decimal`` with two places. Any
division happens on ``fractions.Fraction`` so results are exact until the single,
explicit rounding step.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction

BP_PER_WHOLE = 10_000

_AMOUNT_RE = re.compile(r"^-?\d+(\.\d+)?$")
_HMM_RE = re.compile(r"^(?P<h>\d+):(?P<m>[0-5]\d)$")


class ParseError(ValueError):
    """A value from a form or CSV file could not be read."""


def _clean_number(raw: str) -> tuple[str, bool]:
    text = str(raw).strip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    text = text.replace("$", "").replace(",", "").replace(" ", "").replace(" ", "")
    if text.endswith("-"):  # trailing minus, as some payroll exports write it
        negative = not negative
        text = text[:-1]
    if text.startswith("-"):
        negative = not negative
        text = text[1:]
    return text, negative


def parse_cents(raw: str | int | Decimal | None, *, allow_blank: bool = True) -> int:
    """Read ``"1,234.56"``, ``"$1234"``, ``"(12.50)"`` or ``Decimal`` as integer cents.

    More than two decimal places is an error rather than a silent rounding.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if allow_blank:
            return 0
        raise ParseError("An amount is required.")
    if isinstance(raw, int):
        return raw * 100
    if isinstance(raw, Decimal):
        value = raw
        negative = value < 0
        value = abs(value)
    else:
        text, negative = _clean_number(raw)
        if not _AMOUNT_RE.match(text):
            raise ParseError(f"“{raw}” is not an amount.")
        value = Decimal(text)
    if value.as_tuple().exponent < -2 and value != value.quantize(Decimal("0.01")):
        raise ParseError(f"“{raw}” has more than two decimal places.")
    cents = int((value * 100).to_integral_value())
    return -cents if negative else cents


def parse_hours(raw: str | Decimal | None) -> Decimal:
    """Read ``"38.5"``, ``"1,040"`` or ``"38:30"`` (hours:minutes) as ``Decimal`` hours."""
    if raw is None:
        return Decimal("0.00")
    if isinstance(raw, Decimal):
        value = raw
    else:
        text = str(raw).strip()
        if not text:
            return Decimal("0.00")
        match = _HMM_RE.match(text)
        if match:
            minutes = int(match["h"]) * 60 + int(match["m"])
            value = Decimal(minutes) / Decimal(60)
        else:
            cleaned, negative = _clean_number(text)
            if not _AMOUNT_RE.match(cleaned):
                raise ParseError(f"“{raw}” is not a number of hours.")
            try:
                value = Decimal(cleaned)
            except InvalidOperation as exc:  # pragma: no cover - guarded by the regex
                raise ParseError(f"“{raw}” is not a number of hours.") from exc
            if negative:
                value = -value
    return value.quantize(Decimal("0.01"))


def parse_percent_bp(raw: str | int | Decimal) -> int:
    """Read ``"20"``, ``"20%"`` or ``"12.5"`` as basis points (2000, 2000, 1250)."""
    text = str(raw).strip().rstrip("%").strip()
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ParseError(f"“{raw}” is not a percentage.") from exc
    bp = value * 100
    if bp != bp.to_integral_value():
        raise ParseError(f"“{raw}” has more than two decimal places.")
    return int(bp)


def format_cents(cents: int | None, *, symbol: str = "$", blank_zero: bool = False) -> str:
    """``123456`` → ``"$1,234.56"``; negatives use a leading minus sign."""
    if cents is None:
        return ""
    if blank_zero and cents == 0:
        return "–"
    sign = "−" if cents < 0 else ""
    whole, frac = divmod(abs(int(cents)), 100)
    return f"{sign}{symbol}{whole:,}.{frac:02d}"


def cents_to_decimal_str(cents: int) -> str:
    """``-123456`` → ``"-1234.56"`` for machine-readable exports."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(int(cents)), 100)
    return f"{sign}{whole}.{frac:02d}"


def format_bp(bp: int | None, *, places: int | None = None) -> str:
    """``2000`` → ``"20%"``; ``1250`` → ``"12.5%"``."""
    if bp is None:
        return ""
    value = Decimal(bp) / 100
    if places is not None:
        return f"{value:.{places}f}%"
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}%"


def round_half_up(value: Fraction) -> int:
    """Round a fraction to the nearest integer, halves away from zero."""
    if value >= 0:
        return math.floor(value + Fraction(1, 2))
    return -math.floor(-value + Fraction(1, 2))


def ceil_fraction(value: Fraction) -> int:
    return math.ceil(value)


def apportion(total: int, weights: list[Fraction | int]) -> list[int]:
    """Split ``total`` cents across ``weights`` so the parts add up exactly to ``total``.

    Uses the largest-remainder (Hamilton) method on exact fractions. Ties go to the
    earlier weight, so the result is deterministic for a given input order.
    """
    if total == 0 or not weights:
        return [0] * len(weights)
    weight_sum = sum((Fraction(w) for w in weights), Fraction(0))
    if weight_sum <= 0:
        raise ValueError("Weights must add up to more than zero.")
    sign = -1 if total < 0 else 1
    magnitude = abs(total)
    exact = [Fraction(magnitude) * Fraction(w) / weight_sum for w in weights]
    parts = [math.floor(x) for x in exact]
    shortfall = magnitude - sum(parts)
    order = sorted(range(len(exact)), key=lambda i: (-(exact[i] - parts[i]), i))
    for i in order[:shortfall]:
        parts[i] += 1
    return [sign * p for p in parts]
