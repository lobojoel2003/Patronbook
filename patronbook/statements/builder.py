"""Everything one member's statement says, gathered in one place for HTML and PDF."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Sum
from django.utils import timezone

from patronbook.coop.models import Cooperative, Member
from patronbook.patronage.models import FiscalYear, MemberAllocation, Redemption
from patronbook.patronage.services import CapitalAccount, HeldTranche, capital_account


@dataclass
class HistoryRow:
    allocation: MemberAllocation
    redeemed_cents: int
    loss_applied_cents: int
    outstanding_cents: int

    @property
    def year(self) -> int:
        return self.allocation.fiscal_year.year

    @property
    def status(self) -> str:
        a = self.allocation
        if a.is_loss:
            return "Loss charged"
        if a.retained_cents == 0:
            return "Paid in full"
        if self.outstanding_cents == 0:
            return "Paid out" if self.redeemed_cents else "Used to cover a loss"
        if self.redeemed_cents:
            return "Partly paid out"
        return "Held"


@dataclass
class MemberStatement:
    coop: Cooperative
    member: Member
    fiscal_year: FiscalYear | None
    allocation: MemberAllocation | None
    account: CapitalAccount
    history: list[HistoryRow]
    payouts: list[Redemption]
    generated_on: object
    year_pool_cents: int = 0

    @property
    def year_collective_cents(self) -> int:
        if not self.fiscal_year or self.fiscal_year.net_margin_cents is None:
            return 0
        return self.fiscal_year.net_margin_cents - self.year_pool_cents

    @property
    def held_cents(self) -> int:
        return self.account.held_cents

    @property
    def this_year_tranche(self) -> HeldTranche | None:
        if not self.allocation:
            return None
        return self.account.tranche_for(self.allocation.pk)

    @property
    def this_year_held_cents(self) -> int:
        tranche = self.this_year_tranche
        if tranche:
            return tranche.outstanding_cents
        return self.allocation.retained_cents if self.allocation else 0

    @property
    def schedule(self) -> list[tuple[int, int]]:
        return self.account.schedule()

    @property
    def schedule_max(self) -> int:
        return max((cents for _, cents in self.schedule), default=0)

    @property
    def total_cash_received_cents(self) -> int:
        return sum(
            a.cash_cents
            for a in self.account.allocations
            if a.fiscal_year.cash_paid_on and not a.is_opening
        )

    @property
    def total_paid_out_cents(self) -> int:
        return sum(p.amount_cents for p in self.payouts)

    @property
    def cash_status(self) -> str:
        fy = self.fiscal_year
        if not self.allocation or not fy:
            return ""
        if self.allocation.cash_cents == 0:
            return "No cash portion"
        if fy.cash_paid_on:
            return f"Paid {fy.cash_paid_on:%B %-d, %Y}"
        return f"Due by {fy.payment_deadline:%B %-d, %Y}"

    @property
    def is_qualified(self) -> bool:
        return bool(self.allocation and self.allocation.notice_type == "qualified")


def statement_years(member: Member) -> list[FiscalYear]:
    return list(
        FiscalYear.objects.filter(allocations__member=member, is_historical=False)
        .distinct()
        .order_by("-year")
    )


def build_statement(member: Member, fiscal_year: FiscalYear | None) -> MemberStatement:
    account = capital_account(member)
    allocation = None
    if fiscal_year is not None:
        allocation = next(
            (a for a in account.allocations if a.fiscal_year_id == fiscal_year.pk), None
        )
    redeemed: dict[int, int] = {}
    payouts = list(
        Redemption.objects.filter(allocation__member=member)
        .select_related("allocation__fiscal_year")
        .order_by("paid_on", "id")
    )
    for p in payouts:
        redeemed[p.allocation_id] = redeemed.get(p.allocation_id, 0) + p.amount_cents
    history = []
    for a in sorted(account.allocations, key=lambda a: a.fiscal_year.year, reverse=True):
        tranche = account.tranche_for(a.pk)
        history.append(
            HistoryRow(
                allocation=a,
                redeemed_cents=redeemed.get(a.pk, 0),
                loss_applied_cents=tranche.loss_applied_cents if tranche else 0,
                outstanding_cents=tranche.outstanding_cents if tranche else 0,
            )
        )
    pool = 0
    if fiscal_year is not None:
        pool = fiscal_year.allocations.aggregate(total=Sum("allocated_cents"))["total"] or 0
    return MemberStatement(
        year_pool_cents=pool,
        coop=Cooperative.load(),
        member=member,
        fiscal_year=fiscal_year,
        allocation=allocation,
        account=account,
        history=history,
        payouts=payouts,
        generated_on=timezone.localdate(),
    )
