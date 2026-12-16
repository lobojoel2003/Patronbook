"""Form fields that let people type money and percentages the way they write them."""

from __future__ import annotations

from django import forms

from patronbook.money import ParseError, format_bp, parse_cents, parse_percent_bp


class MoneyField(forms.CharField):
    """Accepts ``$12,345.67`` and cleans to integer cents."""

    def __init__(self, *args, allow_negative: bool = True, **kwargs):
        self.allow_negative = allow_negative
        kwargs.setdefault("widget", forms.TextInput(attrs={"inputmode": "decimal"}))
        super().__init__(*args, **kwargs)

    def prepare_value(self, value):
        if isinstance(value, int):
            sign = "-" if value < 0 else ""
            whole, frac = divmod(abs(value), 100)
            return f"{sign}{whole:,}.{frac:02d}"
        return value

    def to_python(self, value):
        value = super().to_python(value)
        if value in self.empty_values:
            return None
        try:
            cents = parse_cents(value, allow_blank=False)
        except ParseError as exc:
            raise forms.ValidationError(str(exc)) from exc
        if cents < 0 and not self.allow_negative:
            raise forms.ValidationError("Enter an amount of zero or more.")
        return cents


class PercentField(forms.CharField):
    """Accepts ``20`` or ``20%`` and cleans to basis points (2000)."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "widget", forms.TextInput(attrs={"inputmode": "decimal", "class": "input-percent"})
        )
        super().__init__(*args, **kwargs)

    def prepare_value(self, value):
        if isinstance(value, int):
            return format_bp(value).rstrip("%")
        return value

    def to_python(self, value):
        value = super().to_python(value)
        if value in self.empty_values:
            return None
        try:
            bp = parse_percent_bp(value)
        except ParseError as exc:
            raise forms.ValidationError(str(exc)) from exc
        if not 0 <= bp <= 10_000:
            raise forms.ValidationError("Enter a percentage from 0 to 100.")
        return bp
