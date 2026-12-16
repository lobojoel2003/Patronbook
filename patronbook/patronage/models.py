"""Fiscal years, patronage (hours and wages), allocation options and what was decided."""

from __future__ import annotations

import calendar
import datetime as dt
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.urls import reverse

from patronbook.coop.models import Member, NoticeType, PatronageBasis, bp_validators
from patronbook.ledger.models import JournalEntry
from patronbook.money import format_bp

MINIMUM_QUALIFIED_CASH_BP = 2_000  # IRC §1388(c): at least 20% paid in money


def add_months(day: dt.date, months: int) -> dt.date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return dt.date(year, month, min(day.day, last))


class FiscalYear(models.Model):
    year = models.PositiveIntegerField(
        unique=True,
        validators=[MinValueValidator(1900), MaxValueValidator(2200)],
        help_text="Label fiscal years by the calendar year they end in.",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    net_margin_cents = models.BigIntegerField(
        null=True,
        blank=True,
        help_text="Patronage-sourced net margin available for allocation.",
    )
    basis = models.CharField(
        max_length=10, choices=PatronageBasis.choices, default=PatronageBasis.HOURS
    )
    hours_weight_bp = models.PositiveIntegerField(default=10_000, validators=bp_validators)
    notice_type = models.CharField(
        max_length=15, choices=NoticeType.choices, default=NoticeType.QUALIFIED
    )

    adopted_scenario = models.OneToOneField(
        "Scenario",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="adopted_for",
    )
    adopted_on = models.DateField(null=True, blank=True, help_text="Date the members decided.")
    allocation_entry = models.OneToOneField(
        JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cash_paid_on = models.DateField(null=True, blank=True)
    cash_entry = models.OneToOneField(
        JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_historical = models.BooleanField(
        default=False,
        help_text="Created from opening balances brought over from an earlier system.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-year"]

    def __str__(self) -> str:
        return f"FY{self.year}"

    def get_absolute_url(self) -> str:
        return reverse("fiscal-year", args=[self.year])

    @property
    def label(self) -> str:
        return f"FY{self.year}"

    @property
    def period_label(self) -> str:
        return f"{self.start_date:%b %-d, %Y} – {self.end_date:%b %-d, %Y}"

    @property
    def has_net_margin(self) -> bool:
        return self.net_margin_cents is not None

    @property
    def is_adopted(self) -> bool:
        return self.adopted_scenario_id is not None or self.is_historical

    @property
    def is_paid(self) -> bool:
        return self.cash_paid_on is not None

    @property
    def is_locked(self) -> bool:
        return self.is_adopted

    @property
    def status(self) -> str:
        if self.is_historical:
            return "historical"
        if self.is_paid:
            return "paid"
        if self.is_adopted:
            return "adopted"
        return "draft"

    @property
    def status_label(self) -> str:
        return {
            "historical": "Opening balance",
            "paid": "Allocated & paid",
            "adopted": "Allocated · cash due",
            "draft": "Open for decision",
        }[self.status]

    @property
    def payment_deadline(self) -> dt.date:
        """Cash portion and written notices are due within 8½ months of year end."""
        return add_months(self.end_date, 8) + dt.timedelta(days=15)

    @property
    def minimum_cash_bp(self) -> int:
        return MINIMUM_QUALIFIED_CASH_BP if self.notice_type == NoticeType.QUALIFIED else 0

    def included_records(self):
        return self.patronage_records.filter(included=True)

    def totals(self) -> dict:
        agg = self.included_records().aggregate(hours=Sum("hours"), wages=Sum("wages_cents"))
        return {
            "hours": agg["hours"] or Decimal("0"),
            "wages_cents": agg["wages"] or 0,
            "members": self.included_records().count(),
        }


class RecordSource(models.TextChoices):
    MANUAL = "manual", "Entered by hand"
    IMPORT = "import", "Payroll import"


class PatronageRecord(models.Model):
    fiscal_year = models.ForeignKey(
        FiscalYear, on_delete=models.CASCADE, related_name="patronage_records"
    )
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="patronage_records")
    hours = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    wages_cents = models.BigIntegerField(default=0)
    included = models.BooleanField(
        default=True,
        help_text="Untick for candidates or anyone whose hours do not earn patronage.",
    )
    source = models.CharField(max_length=10, choices=RecordSource.choices)
    import_batch = models.ForeignKey(
        "ImportBatch", null=True, blank=True, on_delete=models.SET_NULL, related_name="records"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["member__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["fiscal_year", "member"], name="one_patronage_record_per_member_year"
            ),
            models.CheckConstraint(condition=models.Q(hours__gte=0), name="hours_not_negative"),
            models.CheckConstraint(
                condition=models.Q(wages_cents__gte=0), name="wages_not_negative"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.member} {self.fiscal_year}: {self.hours}h"


class Scenario(models.Model):
    """One allocation option the members can vote on."""

    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.CASCADE, related_name="scenarios")
    label = models.CharField(max_length=3, help_text="Short label for the ballot, e.g. A.")
    name = models.CharField(max_length=120, blank=True)
    individual_bp = models.PositiveIntegerField(
        "Share to individual accounts", validators=bp_validators
    )
    cash_bp = models.PositiveIntegerField("Paid in cash", validators=bp_validators)
    retention_years = models.PositiveSmallIntegerField(
        "Years held before payout", validators=[MaxValueValidator(30)]
    )
    notes = models.TextField(blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "label"]
        constraints = [
            models.UniqueConstraint(fields=["fiscal_year", "label"], name="unique_scenario_label")
        ]

    def __str__(self) -> str:
        return f"Option {self.label}: {self.summary}"

    @property
    def collective_bp(self) -> int:
        return 10_000 - self.individual_bp

    @property
    def split_label(self) -> str:
        return f"{format_bp(self.individual_bp)} / {format_bp(self.collective_bp)}"

    @property
    def summary(self) -> str:
        return (
            f"{self.split_label} split, {format_bp(self.cash_bp)} cash, "
            f"held {self.retention_years} yr"
        )

    @property
    def display_name(self) -> str:
        return self.name or self.summary


class MemberAllocation(models.Model):
    """What one member was allocated for one fiscal year, frozen when the year is decided."""

    fiscal_year = models.ForeignKey(
        FiscalYear, on_delete=models.PROTECT, related_name="allocations"
    )
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="allocations")
    hours = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    wages_cents = models.BigIntegerField(default=0)
    share_ppm = models.PositiveIntegerField(
        default=0, help_text="Share of the year's patronage, in parts per million."
    )
    allocated_cents = models.BigIntegerField()
    cash_cents = models.BigIntegerField()
    retained_cents = models.BigIntegerField()
    due_year = models.PositiveIntegerField(
        null=True, blank=True, help_text="Planned year the retained amount is paid out."
    )
    notice_type = models.CharField(
        max_length=15, choices=NoticeType.choices, default=NoticeType.QUALIFIED
    )
    is_opening = models.BooleanField(default=False)

    class Meta:
        ordering = ["fiscal_year__year", "member__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["fiscal_year", "member"], name="one_allocation_per_member_year"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    allocated_cents=models.F("cash_cents") + models.F("retained_cents")
                ),
                name="allocation_equals_cash_plus_retained",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.member} {self.fiscal_year}: {self.allocated_cents}"

    @property
    def share_percent(self) -> Decimal:
        return (Decimal(self.share_ppm) / Decimal(10_000)).quantize(Decimal("0.01"))

    @property
    def redeemed_cents(self) -> int:
        return self.redemptions.aggregate(total=Sum("amount_cents"))["total"] or 0

    @property
    def is_loss(self) -> bool:
        return self.allocated_cents < 0


class Redemption(models.Model):
    """A payout of retained patronage from a member's capital account."""

    allocation = models.ForeignKey(
        MemberAllocation, on_delete=models.PROTECT, related_name="redemptions"
    )
    amount_cents = models.BigIntegerField()
    paid_on = models.DateField()
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="redemptions")
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paid_on", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_cents__gt=0), name="redemption_positive"
            )
        ]

    def __str__(self) -> str:
        return f"{self.allocation.member} {self.amount_cents} on {self.paid_on}"


class ImportStatus(models.TextChoices):
    PENDING = "pending", "Waiting for review"
    APPLIED = "applied", "Applied"
    DISCARDED = "discarded", "Discarded"


class ImportBatch(models.Model):
    """A payroll CSV file, kept so every imported hour can be traced to its source."""

    fiscal_year = models.ForeignKey(
        FiscalYear, on_delete=models.CASCADE, related_name="import_batches"
    )
    filename = models.CharField(max_length=255)
    content = models.TextField()
    status = models.CharField(
        max_length=10, choices=ImportStatus.choices, default=ImportStatus.PENDING
    )
    mapping = models.JSONField(default=dict, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    member_count = models.PositiveIntegerField(default=0)
    total_hours = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_wages_cents = models.BigIntegerField(default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name_plural = "import batches"

    def __str__(self) -> str:
        return f"{self.filename} ({self.get_status_display()})"
