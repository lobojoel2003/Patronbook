"""The co-op itself and its members."""

from __future__ import annotations

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse

from patronbook.money import format_bp


class PatronageBasis(models.TextChoices):
    HOURS = "hours", "Hours worked"
    WAGES = "wages", "Gross wages"
    BLEND = "blend", "Blend of hours and wages"


class NoticeType(models.TextChoices):
    QUALIFIED = "qualified", "Qualified written notice"
    NONQUALIFIED = "nonqualified", "Nonqualified written notice"


class DateFormat(models.TextChoices):
    US = "%m/%d/%Y", "MM/DD/YYYY (United States)"
    ISO = "%Y-%m-%d", "YYYY-MM-DD (ISO 8601)"
    INTL = "%d/%m/%Y", "DD/MM/YYYY"


bp_validators = [MinValueValidator(0), MaxValueValidator(10_000)]


class Cooperative(models.Model):
    """Settings for the one co-op this installation serves.

    The payer fields are what appears on Form 1099-PATR.
    """

    name = models.CharField(max_length=200, default="Our Worker Cooperative")
    legal_name = models.CharField(
        max_length=200, blank=True, help_text="As registered with the IRS, if different."
    )
    ein = models.CharField(
        "EIN",
        max_length=10,
        blank=True,
        validators=[RegexValidator(r"^\d{2}-?\d{7}$", "Enter an EIN like 12-3456789.")],
    )
    street = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=2, blank=True)
    postal_code = models.CharField(max_length=10, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    contact_email = models.EmailField(blank=True)

    fiscal_year_end_month = models.PositiveSmallIntegerField(
        default=12, validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    fiscal_year_end_day = models.PositiveSmallIntegerField(
        default=31, validators=[MinValueValidator(1), MaxValueValidator(31)]
    )

    default_basis = models.CharField(
        max_length=10, choices=PatronageBasis.choices, default=PatronageBasis.HOURS
    )
    default_hours_weight_bp = models.PositiveIntegerField(
        "Weight on hours (blend)",
        default=5_000,
        validators=bp_validators,
        help_text="For a blended basis: the share of patronage measured by hours.",
    )
    default_individual_bp = models.PositiveIntegerField(
        "Default share to individual accounts",
        default=6_000,
        validators=bp_validators,
    )
    default_cash_bp = models.PositiveIntegerField(
        "Default cash portion", default=2_000, validators=bp_validators
    )
    default_retention_years = models.PositiveSmallIntegerField(
        "Default years held before payout",
        default=5,
        validators=[MaxValueValidator(30)],
    )
    default_notice_type = models.CharField(
        max_length=15, choices=NoticeType.choices, default=NoticeType.QUALIFIED
    )

    export_date_format = models.CharField(
        max_length=10, choices=DateFormat.choices, default=DateFormat.US
    )
    xero_tax_rate = models.CharField(
        "Xero tax rate name",
        max_length=50,
        default="Tax Exempt",
        help_text="The tax rate Xero should apply to journal lines.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "co-op settings"
        verbose_name_plural = "co-op settings"

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> Cooperative:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def payer_name(self) -> str:
        return self.legal_name or self.name

    @property
    def address_line(self) -> str:
        city_line = " ".join(p for p in [self.state, self.postal_code] if p)
        city_line = ", ".join(p for p in [self.city, city_line] if p)
        return " · ".join(p for p in [self.street, city_line] if p)

    @property
    def default_split_label(self) -> str:
        return (
            f"{format_bp(self.default_individual_bp)} individual / "
            f"{format_bp(10_000 - self.default_individual_bp)} collective"
        )


class MemberStatus(models.TextChoices):
    ACTIVE = "active", "Member"
    CANDIDATE = "candidate", "Candidate"
    FORMER = "former", "Former member"


class Member(models.Model):
    name = models.CharField("Full legal name", max_length=200)
    preferred_name = models.CharField(max_length=100, blank=True)
    member_number = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
        help_text="Your co-op's own member number, if you use one.",
    )
    payroll_id = models.CharField(
        "Payroll employee ID",
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        help_text="Used to match rows when you import hours from payroll.",
    )
    email = models.EmailField(blank=True)
    status = models.CharField(
        max_length=10, choices=MemberStatus.choices, default=MemberStatus.ACTIVE
    )
    joined_on = models.DateField(null=True, blank=True)
    left_on = models.DateField(null=True, blank=True)

    tin = models.CharField(
        "Taxpayer ID (SSN or ITIN)",
        max_length=11,
        blank=True,
        validators=[RegexValidator(r"^\d{3}-?\d{2}-?\d{4}$", "Enter a TIN like 123-45-6789.")],
        help_text="Needed for Form 1099-PATR. Shown masked everywhere except the 1099 export.",
    )
    street = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=2, blank=True)
    postal_code = models.CharField(max_length=10, blank=True)

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="member",
        help_text="The login this member uses to see their own statements.",
    )
    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return reverse("member-detail", args=[self.pk])

    @property
    def display_name(self) -> str:
        return self.preferred_name or self.name

    @property
    def masked_tin(self) -> str:
        digits = "".join(ch for ch in self.tin if ch.isdigit())
        if len(digits) < 4:
            return ""
        return f"•••-••-{digits[-4:]}"

    @property
    def tin_digits(self) -> str:
        return "".join(ch for ch in self.tin if ch.isdigit())

    @property
    def address_line(self) -> str:
        city_line = " ".join(p for p in [self.state, self.postal_code] if p)
        city_line = ", ".join(p for p in [self.city, city_line] if p)
        return " · ".join(p for p in [self.street, city_line] if p)

    @property
    def initials(self) -> str:
        parts = [p for p in self.display_name.replace("-", " ").split() if p]
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()
