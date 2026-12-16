"""Posting to the ledger and reading balances back out."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Sum

from patronbook.coop.models import Member
from patronbook.ledger.models import (
    MEMBER_ROLES,
    AccountRole,
    EntryKind,
    JournalEntry,
    JournalLine,
    LedgerAccount,
)


class LedgerError(Exception):
    """An entry was refused because it would break the ledger's rules."""


@dataclass(frozen=True)
class Line:
    role: str
    amount_cents: int
    member: Member | None = None
    description: str = ""


def accounts_by_role() -> dict[str, LedgerAccount]:
    accounts = {account.role: account for account in LedgerAccount.objects.all()}
    missing = set(AccountRole.values) - set(accounts)
    if missing:
        raise LedgerError(f"Chart of accounts is incomplete; missing {sorted(missing)}.")
    return accounts


@transaction.atomic
def post_entry(
    *,
    date: dt.date,
    kind: str,
    memo: str,
    lines: Iterable[Line],
    fiscal_year: int | None = None,
    user=None,
    reverses: JournalEntry | None = None,
) -> JournalEntry:
    """Validate and save one balanced journal entry. Zero-amount lines are dropped."""
    kept = [line for line in lines if line.amount_cents]
    if len(kept) < 2:
        raise LedgerError("A journal entry needs at least two non-zero lines.")
    total = sum(line.amount_cents for line in kept)
    if total != 0:
        raise LedgerError(f"Journal entry does not balance (off by {total} cents).")
    for line in kept:
        needs_member = line.role in MEMBER_ROLES
        if needs_member and line.member is None:
            raise LedgerError(f"Lines on {line.role} must name a member.")
        if not needs_member and line.member is not None:
            raise LedgerError(f"Lines on {line.role} must not name a member.")

    accounts = accounts_by_role()
    entry = JournalEntry.objects.create(
        date=date,
        kind=kind,
        memo=memo[:255],
        fiscal_year=fiscal_year,
        created_by=user if getattr(user, "is_authenticated", False) else None,
        reverses=reverses,
    )
    JournalLine.objects.bulk_create(
        JournalLine(
            entry=entry,
            account=accounts[line.role],
            member=line.member,
            amount_cents=line.amount_cents,
            description=line.description[:255],
        )
        for line in kept
    )
    return entry


@transaction.atomic
def reverse_entry(entry: JournalEntry, *, date: dt.date, memo: str, user=None) -> JournalEntry:
    if entry.is_reversed:
        raise LedgerError(f"{entry.number} has already been reversed.")
    if entry.kind == EntryKind.REVERSAL:
        raise LedgerError("A reversal cannot itself be reversed; post a new entry instead.")
    lines = [
        Line(
            role=line.account.role,
            amount_cents=-line.amount_cents,
            member=line.member,
            description=f"Reverses {entry.number}: {line.description}"[:255],
        )
        for line in entry.lines.select_related("account", "member")
    ]
    return post_entry(
        date=date,
        kind=EntryKind.REVERSAL,
        memo=memo,
        lines=lines,
        fiscal_year=entry.fiscal_year,
        user=user,
        reverses=entry,
    )


def account_balance(
    role: str, *, member: Member | None = None, as_of: dt.date | None = None
) -> int:
    """Natural balance of an account (credit-normal accounts come back positive)."""
    account = LedgerAccount.objects.get(role=role)
    lines = JournalLine.objects.filter(account=account)
    if member is not None:
        lines = lines.filter(member=member)
    if as_of is not None:
        lines = lines.filter(entry__date__lte=as_of)
    return account.natural_balance(lines.balance())


def member_capital_balances() -> dict[int, int]:
    """Member id → amount held in that member's internal capital account."""
    rows = (
        JournalLine.objects.filter(account__role=AccountRole.MEMBER_CAPITAL)
        .values("member_id")
        .annotate(total=Sum("amount_cents"))
    )
    return {row["member_id"]: -row["total"] for row in rows}


def member_payable_balances() -> dict[int, int]:
    rows = (
        JournalLine.objects.filter(account__role=AccountRole.PATRONAGE_PAYABLE)
        .values("member_id")
        .annotate(total=Sum("amount_cents"))
    )
    return {row["member_id"]: -row["total"] for row in rows}


@dataclass(frozen=True)
class TrialBalanceRow:
    account: LedgerAccount
    debit_cents: int
    credit_cents: int

    @property
    def natural_cents(self) -> int:
        return self.account.natural_balance(self.debit_cents - self.credit_cents)


def trial_balance(as_of: dt.date | None = None) -> list[TrialBalanceRow]:
    lines = JournalLine.objects.all()
    if as_of is not None:
        lines = lines.filter(entry__date__lte=as_of)
    sums: dict[int, int] = defaultdict(int)
    for row in lines.values("account_id").annotate(total=Sum("amount_cents")):
        sums[row["account_id"]] = row["total"]
    rows = []
    for account in LedgerAccount.objects.all():
        total = sums.get(account.pk, 0)
        rows.append(
            TrialBalanceRow(
                account=account,
                debit_cents=total if total > 0 else 0,
                credit_cents=-total if total < 0 else 0,
            )
        )
    return rows


def ledger_is_balanced() -> bool:
    return JournalLine.objects.balance() == 0
