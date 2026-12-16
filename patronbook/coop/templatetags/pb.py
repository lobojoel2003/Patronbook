"""Template filters for money, percentages and hours."""

from __future__ import annotations

from decimal import Decimal

from django import template

from patronbook.money import cents_to_decimal_str, format_bp, format_cents

register = template.Library()


@register.filter
def money(cents):
    """``123456|money`` → ``$1,234.56``."""
    if cents in (None, ""):
        return "—"
    return format_cents(int(cents))


@register.filter
def money_dash(cents):
    """Like ``money`` but shows a dash for zero, for dense tables."""
    if cents in (None, ""):
        return "—"
    return format_cents(int(cents), blank_zero=True)


@register.filter
def money_whole(cents):
    """``123456|money_whole`` → ``$1,235`` for headline figures."""
    if cents in (None, ""):
        return "—"
    value = int(cents)
    dollars = (abs(value) + 50) // 100
    sign = "−" if value < 0 else ""
    return f"{sign}${dollars:,}"


@register.filter
def money_compact(cents):
    """``1234500|money_compact`` → ``$12.3K``, for chart axes and labels."""
    if cents in (None, ""):
        return ""
    dollars = int(cents) / 100
    sign = "−" if dollars < 0 else ""
    dollars = abs(dollars)
    if dollars >= 1_000_000:
        return f"{sign}${dollars / 1_000_000:.1f}M".replace(".0M", "M")
    if dollars >= 10_000:
        return f"{sign}${dollars / 1_000:.0f}K"
    if dollars >= 1_000:
        return f"{sign}${dollars / 1_000:.1f}K".replace(".0K", "K")
    return f"{sign}${dollars:,.0f}"


@register.filter
def bp(value):
    """``2000|bp`` → ``20%``."""
    if value in (None, ""):
        return "—"
    return format_bp(int(value))


@register.filter
def hours(value):
    if value in (None, ""):
        return "—"
    value = Decimal(value)
    if value == value.to_integral_value():
        return f"{value:,.0f}"
    return f"{value:,.2f}"


@register.filter
def percent_of(part, whole):
    """Width (0–100) of ``part`` as a share of ``whole``, for CSS bars."""
    try:
        part, whole = abs(float(part)), abs(float(whole))
    except (TypeError, ValueError):
        return 0
    if whole <= 0:
        return 0
    return round(min(100.0, part * 100.0 / whole), 2)


@register.filter
def ppm_percent(value):
    """Parts per million → ``"12.34%"``."""
    if value in (None, ""):
        return "—"
    return f"{Decimal(int(value)) / Decimal(10_000):.2f}%"


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def money_plain(cents):
    """``123456|money_plain`` → ``1234.56`` for form inputs and machine-readable text."""
    if cents in (None, ""):
        return ""
    return cents_to_decimal_str(int(cents))
