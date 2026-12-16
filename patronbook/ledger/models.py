"""A small double-entry ledger with a member sub-ledger.

Every journal line carries a signed amount in cents: positive for a debit, negative for
a credit. A journal entry is only ever created through ``patronbook.ledger.services``,
which refuses anything that does not balance to zero. Posted entries are never edited or
deleted; mistakes are corrected with a reversing entry.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q, Sum

from patronbook.coop.models import Member


class AccountKind(models.TextChoices):
    ASSET = "asset", "Asset"
    LIABILITY = "liability", "Liability"
    EQUITY = "equity", "Equity"


class AccountRole(models.TextChoices):
    CASH = "cash", "Cash"
    PATRONAGE_PAYABLE = "patronage_payable", "Patronage dividends payable"
    COLLECTIVE_RESERVE = "collective_reserve", "Collective reserve"
    MEMBER_CAPITAL = "member_capital", "Members' internal capital accounts"
    NET_MARGIN = "net_margin", "Net margin to allocate"
    OPENING_BALANCE = "opening_balance", "Opening balance equity"


#: Accounts whose lines must name a member.
MEMBER_ROLES = frozenset({AccountRole.MEMBER_CAPITAL, AccountRole.PATRONAGE_PAYABLE})

#: Accounts with a natural credit balance; their balance is shown as -sum(lines).
CREDIT_NORMAL = frozenset({AccountKind.LIABILITY, AccountKind.EQUITY})


class LedgerAccount(models.Model):
    role = models.CharField(max_length=30, choices=AccountRole.choices, unique=True)
    kind = models.CharField(max_length=10, choices=AccountKind.choices)
    code = models.CharField("Account number", max_length=20)
    name = models.CharField(max_length=120)
    external_name = models.CharField(
        "QuickBooks account name",
        max_length=120,
        help_text="The account name exactly as it appears in QuickBooks.",
    )
    external_code = models.CharField(
        "Xero account code",
        max_length=20,
        help_text="The account code exactly as it appears in Xero's chart of accounts.",
    )

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"

    @property
    def is_credit_normal(self) -> bool:
        return self.kind in CREDIT_NORMAL

    @property
    def is_member_ledger(self) -> bool:
        return self.role in MEMBER_ROLES

    def natural_balance(self, raw_sum: int) -> int:
        return -raw_sum if self.is_credit_normal else raw_sum


class EntryKind(models.TextChoices):
    ALLOCATION = "allocation", "Patronage allocation"
    CASH_PAYMENT = "cash_payment", "Cash portion paid"
    REDEMPTION = "redemption", "Capital account payout"
    OPENING = "opening", "Opening balance"
    REVERSAL = "reversal", "Reversal"


class JournalEntryQuerySet(models.QuerySet):
    def for_fiscal_year(self, year: int):
        return self.filter(fiscal_year=year)


class JournalEntry(models.Model):
    date = models.DateField()
    kind = models.CharField(max_length=20, choices=EntryKind.choices)
    memo = models.CharField(max_length=255)
    fiscal_year = models.PositiveIntegerField(
        null=True, blank=True, db_index=True, help_text="The fiscal year this entry relates to."
    )
    reverses = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversed_by",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = JournalEntryQuerySet.as_manager()

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "journal entries"

    def __str__(self) -> str:
        return f"{self.number} {self.memo}"

    @property
    def number(self) -> str:
        return f"PB-{self.pk:05d}" if self.pk else "PB-new"

    @property
    def total_debits(self) -> int:
        return sum(line.amount_cents for line in self.lines.all() if line.amount_cents > 0)

    @property
    def is_reversed(self) -> bool:
        return hasattr(self, "reversed_by")

    def delete(self, *args, **kwargs):
        from patronbook.ledger.services import LedgerError

        raise LedgerError("Posted journal entries cannot be deleted. Post a reversal instead.")


class JournalLineQuerySet(models.QuerySet):
    def balance(self) -> int:
        return self.aggregate(total=Sum("amount_cents"))["total"] or 0


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="lines")
    member = models.ForeignKey(
        Member, null=True, blank=True, on_delete=models.PROTECT, related_name="journal_lines"
    )
    amount_cents = models.BigIntegerField(help_text="Debit is positive, credit is negative.")
    description = models.CharField(max_length=255, blank=True)

    objects = JournalLineQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(amount_cents=0), name="journal_line_amount_not_zero"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.account.code} {self.amount_cents}"

    @property
    def debit_cents(self) -> int:
        return self.amount_cents if self.amount_cents > 0 else 0

    @property
    def credit_cents(self) -> int:
        return -self.amount_cents if self.amount_cents < 0 else 0
