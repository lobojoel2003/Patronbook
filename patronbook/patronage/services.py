"""The yearly cycle: open a year, compare options, adopt one, pay cash, pay out later.

Every function that changes money posts a balanced journal entry through
``patronbook.ledger.services.post_entry`` inside one database transaction, so the
ledger and the allocation records can never disagree.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Prefetch, Sum

from patronbook.coop.models import Cooperative, Member, NoticeType, PatronageBasis
from patronbook.ledger.models import AccountRole, EntryKind
from patronbook.ledger.services import Line, post_entry, reverse_entry
from patronbook.money import BP_PER_WHOLE, format_bp
from patronbook.patronage.engine import (
    Allocation,
    AllocationError,
    Patronage,
    Policy,
    Tranche,
    allocate,
    apply_losses,
)
from patronbook.patronage.models import (
    FiscalYear,
    MemberAllocation,
    Redemption,
    Scenario,
    add_months,
)


class WorkflowError(Exception):
    """An action is not allowed in the fiscal year's current state."""


# --------------------------------------------------------------------------- years


def fiscal_year_dates(coop: Cooperative, year: int) -> tuple[dt.date, dt.date]:
    """Start and end dates of the fiscal year that ends in ``year``."""
    month, day = coop.fiscal_year_end_month, coop.fiscal_year_end_day
    last = calendar.monthrange(year, month)[1]
    end = dt.date(year, month, min(day, last))
    if end.day == last:  # a month-end year starts on the 1st of the following month
        start = add_months(dt.date(year - 1, month, 1), 1)
    else:
        start = add_months(end, -12) + dt.timedelta(days=1)
    return start, end


def default_scenarios(coop: Cooperative) -> list[dict]:
    """Three starting options: the co-op's default, more cash, and more to members."""
    base = {
        "individual_bp": coop.default_individual_bp,
        "cash_bp": coop.default_cash_bp,
        "retention_years": coop.default_retention_years,
    }
    more_cash = {**base, "cash_bp": min(BP_PER_WHOLE, base["cash_bp"] + 1_000)}
    more_individual = {**base, "individual_bp": min(BP_PER_WHOLE, base["individual_bp"] + 1_000)}
    options, seen = [], set()
    for option in (base, more_cash, more_individual):
        key = (option["individual_bp"], option["cash_bp"], option["retention_years"])
        if key not in seen:
            seen.add(key)
            options.append(option)
    return options


@transaction.atomic
def create_fiscal_year(year: int, *, net_margin_cents: int | None = None) -> FiscalYear:
    if FiscalYear.objects.filter(year=year).exists():
        raise WorkflowError(f"FY{year} already exists.")
    coop = Cooperative.load()
    start, end = fiscal_year_dates(coop, year)
    weight = {
        PatronageBasis.HOURS: BP_PER_WHOLE,
        PatronageBasis.WAGES: 0,
        PatronageBasis.BLEND: coop.default_hours_weight_bp,
    }[coop.default_basis]
    fy = FiscalYear.objects.create(
        year=year,
        start_date=start,
        end_date=end,
        net_margin_cents=net_margin_cents,
        basis=coop.default_basis,
        hours_weight_bp=weight,
        notice_type=coop.default_notice_type,
    )
    for position, option in enumerate(default_scenarios(coop)):
        Scenario.objects.create(
            fiscal_year=fy, label="ABCDEFGH"[position], position=position, **option
        )
    return fy


def next_scenario_label(fy: FiscalYear) -> str:
    used = set(fy.scenarios.values_list("label", flat=True))
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if letter not in used:
            return letter
    raise WorkflowError("This year already has 26 options.")


def ensure_editable(fy: FiscalYear) -> None:
    if fy.is_locked:
        raise WorkflowError(
            f"{fy.label} has already been decided. Reopen it before changing patronage or options."
        )


# ------------------------------------------------------------------- allocation


def policy_for(fy: FiscalYear, scenario: Scenario) -> Policy:
    weight = {
        PatronageBasis.HOURS: BP_PER_WHOLE,
        PatronageBasis.WAGES: 0,
        PatronageBasis.BLEND: fy.hours_weight_bp,
    }[fy.basis]
    return Policy(
        individual_bp=scenario.individual_bp,
        cash_bp=scenario.cash_bp,
        retention_years=scenario.retention_years,
        hours_weight_bp=weight,
    )


def patronage_inputs(fy: FiscalYear) -> list[Patronage]:
    return [
        Patronage(member_id=r.member_id, hours=r.hours, wages_cents=r.wages_cents)
        for r in fy.included_records()
    ]


def compute_allocation(fy: FiscalYear, scenario: Scenario) -> Allocation:
    if fy.net_margin_cents is None:
        raise AllocationError("Enter the year's net margin first.")
    return allocate(
        fiscal_year=fy.year,
        net_margin_cents=fy.net_margin_cents,
        patronage=patronage_inputs(fy),
        policy=policy_for(fy, scenario),
    )


@dataclass
class ScenarioResult:
    scenario: Scenario
    allocation: Allocation | None
    error: str = ""
    warnings: list[str] = field(default_factory=list)


def scenario_warnings(fy: FiscalYear, scenario: Scenario) -> list[str]:
    warnings = []
    if (
        fy.notice_type == NoticeType.QUALIFIED
        and scenario.individual_bp > 0
        and scenario.cash_bp < fy.minimum_cash_bp
        and (fy.net_margin_cents or 0) > 0
    ):
        warnings.append(
            f"Pays {format_bp(scenario.cash_bp)} in cash. Qualified written notices need at "
            f"least {format_bp(fy.minimum_cash_bp)} paid in cash."
        )
    return warnings


def compare_scenarios(fy: FiscalYear) -> list[ScenarioResult]:
    results = []
    for scenario in fy.scenarios.all():
        try:
            allocation = compute_allocation(fy, scenario)
            results.append(
                ScenarioResult(scenario, allocation, warnings=scenario_warnings(fy, scenario))
            )
        except AllocationError as exc:
            results.append(ScenarioResult(scenario, None, error=str(exc)))
    return results


def allocation_lines(allocation: Allocation, members: dict[int, Member]) -> list[Line]:
    year = allocation.fiscal_year
    lines = [
        Line(
            AccountRole.NET_MARGIN, allocation.net_margin_cents, description=f"FY{year} net margin"
        ),
        Line(
            AccountRole.COLLECTIVE_RESERVE,
            -allocation.collective_cents,
            description=f"FY{year} to collective reserve",
        ),
    ]
    for share in allocation.members:
        member = members[share.member_id]
        lines.append(
            Line(
                AccountRole.MEMBER_CAPITAL,
                -share.retained_cents,
                member=member,
                description=f"FY{year} patronage retained",
            )
        )
        lines.append(
            Line(
                AccountRole.PATRONAGE_PAYABLE,
                -share.cash_cents,
                member=member,
                description=f"FY{year} patronage cash portion",
            )
        )
    return lines


@transaction.atomic
def adopt_scenario(
    fy: FiscalYear, scenario: Scenario, *, decided_on: dt.date, user=None
) -> FiscalYear:
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    if fy.is_adopted:
        raise WorkflowError(f"{fy.label} has already been decided.")
    if scenario.fiscal_year_id != fy.pk:
        raise WorkflowError("That option belongs to a different year.")
    warnings = scenario_warnings(fy, scenario)
    if warnings:
        raise WorkflowError(warnings[0])
    allocation = compute_allocation(fy, scenario)

    members = Member.objects.in_bulk([m.member_id for m in allocation.members])
    MemberAllocation.objects.bulk_create(
        MemberAllocation(
            fiscal_year=fy,
            member=members[share.member_id],
            hours=share.hours,
            wages_cents=share.wages_cents,
            share_ppm=share.share_ppm,
            allocated_cents=share.allocated_cents,
            cash_cents=share.cash_cents,
            retained_cents=share.retained_cents,
            due_year=share.due_year,
            notice_type=fy.notice_type,
        )
        for share in allocation.members
    )

    lines = allocation_lines(allocation, members)
    entry = None
    if any(line.amount_cents for line in lines):
        entry = post_entry(
            date=fy.end_date,
            kind=EntryKind.ALLOCATION,
            memo=f"{fy.label} patronage allocation — Option {scenario.label}: {scenario.summary}",
            lines=lines,
            fiscal_year=fy.year,
            user=user,
        )
    fy.adopted_scenario = scenario
    fy.adopted_on = decided_on
    fy.allocation_entry = entry
    fy.save(update_fields=["adopted_scenario", "adopted_on", "allocation_entry"])
    return fy


@transaction.atomic
def reopen_fiscal_year(fy: FiscalYear, *, on: dt.date, user=None) -> FiscalYear:
    """Undo a decision that has not been acted on yet (no cash paid, nothing paid out)."""
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    if fy.is_historical:
        raise WorkflowError("Opening balances cannot be reopened.")
    if not fy.is_adopted:
        raise WorkflowError(f"{fy.label} is still open.")
    if fy.is_paid:
        raise WorkflowError(
            f"The cash portion for {fy.label} has been paid; it cannot be reopened."
        )
    if Redemption.objects.filter(allocation__fiscal_year=fy).exists():
        raise WorkflowError(
            f"Payouts were made from {fy.label} allocations; it cannot be reopened."
        )
    if fy.allocation_entry:
        reverse_entry(
            fy.allocation_entry,
            date=on,
            memo=f"{fy.label} allocation reopened",
            user=user,
        )
    fy.allocations.all().delete()
    fy.adopted_scenario = None
    fy.adopted_on = None
    fy.allocation_entry = None
    fy.save(update_fields=["adopted_scenario", "adopted_on", "allocation_entry"])
    return fy


@transaction.atomic
def record_cash_payment(fy: FiscalYear, *, paid_on: dt.date, user=None) -> FiscalYear:
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    if not fy.is_adopted or fy.is_historical:
        raise WorkflowError(f"Decide {fy.label}'s allocation before paying the cash portion.")
    if fy.is_paid:
        raise WorkflowError(f"The cash portion for {fy.label} is already recorded as paid.")
    if paid_on < fy.end_date:
        raise WorkflowError("The cash portion cannot be paid before the year has ended.")
    allocations = list(fy.allocations.select_related("member").filter(cash_cents__gt=0))
    total = sum(a.cash_cents for a in allocations)
    entry = None
    if total:
        lines = [
            Line(
                AccountRole.PATRONAGE_PAYABLE,
                a.cash_cents,
                member=a.member,
                description=f"{fy.label} patronage cash portion paid",
            )
            for a in allocations
        ]
        lines.append(
            Line(AccountRole.CASH, -total, description=f"{fy.label} patronage cash portion")
        )
        entry = post_entry(
            date=paid_on,
            kind=EntryKind.CASH_PAYMENT,
            memo=f"{fy.label} patronage cash portion paid to {len(allocations)} members",
            lines=lines,
            fiscal_year=fy.year,
            user=user,
        )
    fy.cash_paid_on = paid_on
    fy.cash_entry = entry
    fy.save(update_fields=["cash_paid_on", "cash_entry"])
    return fy


# ------------------------------------------------------------------ capital accounts


@dataclass
class HeldTranche:
    """A member's retained allocation from one year, with what is still owed."""

    allocation: MemberAllocation
    redeemed_cents: int
    loss_applied_cents: int

    @property
    def outstanding_cents(self) -> int:
        return self.allocation.retained_cents - self.redeemed_cents - self.loss_applied_cents

    @property
    def fiscal_year(self) -> int:
        return self.allocation.fiscal_year.year

    @property
    def due_year(self) -> int | None:
        return self.allocation.due_year


@dataclass
class CapitalAccount:
    member: Member
    allocations: list[MemberAllocation]
    tranches: list[HeldTranche]
    unabsorbed_loss_cents: int

    @property
    def held_cents(self) -> int:
        return sum(t.outstanding_cents for t in self.tranches) + self.unabsorbed_loss_cents

    @property
    def open_tranches(self) -> list[HeldTranche]:
        return [t for t in self.tranches if t.outstanding_cents > 0]

    @property
    def next_payout(self) -> HeldTranche | None:
        open_ = self.open_tranches
        return min(open_, key=lambda t: (t.due_year or 0, t.fiscal_year)) if open_ else None

    def schedule(self) -> list[tuple[int, int]]:
        """(due year, amount still held) pairs, soonest first."""
        totals: dict[int, int] = defaultdict(int)
        for t in self.open_tranches:
            totals[t.due_year or 0] += t.outstanding_cents
        return sorted(totals.items())

    def tranche_for(self, allocation_id: int) -> HeldTranche | None:
        for t in self.tranches:
            if t.allocation.pk == allocation_id:
                return t
        return None


def _redeemed_by_allocation(allocation_ids: list[int]) -> dict[int, int]:
    rows = (
        Redemption.objects.filter(allocation_id__in=allocation_ids)
        .values("allocation_id")
        .annotate(total=Sum("amount_cents"))
    )
    return {row["allocation_id"]: row["total"] for row in rows}


def build_capital_account(
    member: Member, allocations: list[MemberAllocation], redeemed
) -> CapitalAccount:
    engine_tranches = [
        Tranche(
            key=a.pk,
            fiscal_year=a.fiscal_year.year,
            due_year=a.due_year,
            retained_cents=a.retained_cents,
            redeemed_cents=redeemed.get(a.pk, 0),
        )
        for a in allocations
    ]
    positives, unabsorbed = apply_losses(engine_tranches)
    by_key = {a.pk: a for a in allocations}
    held = [HeldTranche(by_key[t.key], t.redeemed_cents, t.loss_applied_cents) for t in positives]
    held.sort(key=lambda t: (t.due_year or 0, t.fiscal_year))
    return CapitalAccount(member, allocations, held, unabsorbed)


def capital_account(member: Member) -> CapitalAccount:
    allocations = list(
        member.allocations.select_related("fiscal_year").order_by("fiscal_year__year")
    )
    redeemed = _redeemed_by_allocation([a.pk for a in allocations])
    return build_capital_account(member, allocations, redeemed)


def all_capital_accounts(members=None) -> list[CapitalAccount]:
    members = members if members is not None else Member.objects.all()
    members = members.prefetch_related(
        Prefetch(
            "allocations",
            queryset=MemberAllocation.objects.select_related("fiscal_year").order_by(
                "fiscal_year__year"
            ),
        )
    )
    members = list(members)
    all_allocs = [a for m in members for a in m.allocations.all()]
    redeemed = _redeemed_by_allocation([a.pk for a in all_allocs])
    return [build_capital_account(m, list(m.allocations.all()), redeemed) for m in members]


def payout_schedule(accounts: list[CapitalAccount] | None = None) -> list[tuple[int, int]]:
    """Total still held across all members, grouped by planned payout year."""
    accounts = accounts if accounts is not None else all_capital_accounts()
    totals: dict[int, int] = defaultdict(int)
    for account in accounts:
        for year, cents in account.schedule():
            totals[year] += cents
    return sorted(totals.items())


@dataclass(frozen=True)
class DuePayout:
    member: Member
    tranche: HeldTranche


def payouts_due(through_year: int) -> list[DuePayout]:
    due = []
    for account in all_capital_accounts():
        for tranche in account.open_tranches:
            if tranche.due_year is not None and tranche.due_year <= through_year:
                due.append(DuePayout(account.member, tranche))
    due.sort(key=lambda d: (d.tranche.due_year, d.member.name))
    return due


@transaction.atomic
def record_redemptions(
    items: list[tuple[MemberAllocation, int]], *, paid_on: dt.date, note: str = "", user=None
) -> list[Redemption]:
    """Pay out retained amounts. ``items`` pairs an allocation with the cents to pay."""
    if not items:
        raise WorkflowError("Choose at least one amount to pay out.")
    lines: list[Line] = []
    accounts: dict[int, CapitalAccount] = {}
    planned: dict[int, int] = defaultdict(int)
    for allocation, amount in items:
        if amount <= 0:
            raise WorkflowError("Payout amounts must be more than zero.")
        member = allocation.member
        if member.pk not in accounts:
            accounts[member.pk] = capital_account(member)
        tranche = accounts[member.pk].tranche_for(allocation.pk)
        available = tranche.outstanding_cents if tranche else 0
        planned[allocation.pk] += amount
        if planned[allocation.pk] > available:
            raise WorkflowError(
                f"{member.name}'s FY{allocation.fiscal_year.year} balance is "
                f"{available / 100:,.2f}; cannot pay out {planned[allocation.pk] / 100:,.2f}."
            )
        lines.append(
            Line(
                AccountRole.MEMBER_CAPITAL,
                amount,
                member=member,
                description=f"Payout of FY{allocation.fiscal_year.year} retained patronage",
            )
        )
    total = sum(amount for _, amount in items)
    lines.append(Line(AccountRole.CASH, -total, description="Capital account payouts"))
    member_count = len({a.member_id for a, _ in items})
    entry = post_entry(
        date=paid_on,
        kind=EntryKind.REDEMPTION,
        memo=note or f"Capital account payouts to {member_count} member(s)",
        lines=lines,
        user=user,
    )
    return [
        Redemption.objects.create(
            allocation=allocation, amount_cents=amount, paid_on=paid_on, entry=entry, note=note
        )
        for allocation, amount in items
    ]


# ------------------------------------------------------------------ opening balances


@dataclass(frozen=True)
class OpeningBalance:
    member: Member
    year: int
    retained_cents: int
    due_year: int | None
    cash_cents: int = 0
    notice_type: str = NoticeType.QUALIFIED


@transaction.atomic
def record_opening_balances(
    rows: list[OpeningBalance], *, as_of: dt.date, user=None
) -> list[MemberAllocation]:
    """Bring over amounts still held from an earlier spreadsheet or system."""
    if not rows:
        raise WorkflowError("There are no opening balances to record.")
    coop = Cooperative.load()
    created = []
    lines: list[Line] = []
    for row in rows:
        if row.retained_cents <= 0:
            raise WorkflowError(f"{row.member.name}: opening balances must be more than zero.")
        fy = FiscalYear.objects.filter(year=row.year).first()
        if fy is None:
            start, end = fiscal_year_dates(coop, row.year)
            fy = FiscalYear.objects.create(
                year=row.year,
                start_date=start,
                end_date=end,
                is_historical=True,
                notice_type=row.notice_type,
            )
        elif not fy.is_historical:
            raise WorkflowError(
                f"FY{row.year} is managed in Patronbook; "
                "opening balances are only for earlier years."
            )
        if fy.allocations.filter(member=row.member).exists():
            raise WorkflowError(f"{row.member.name} already has an FY{row.year} balance.")
        created.append(
            MemberAllocation.objects.create(
                fiscal_year=fy,
                member=row.member,
                allocated_cents=row.retained_cents + row.cash_cents,
                cash_cents=row.cash_cents,
                retained_cents=row.retained_cents,
                due_year=row.due_year,
                notice_type=row.notice_type,
                is_opening=True,
            )
        )
        lines.append(
            Line(
                AccountRole.MEMBER_CAPITAL,
                -row.retained_cents,
                member=row.member,
                description=f"Opening balance: FY{row.year} retained patronage",
            )
        )
    total = sum(r.retained_cents for r in rows)
    lines.append(
        Line(AccountRole.OPENING_BALANCE, total, description="Capital accounts brought forward")
    )
    post_entry(
        date=as_of,
        kind=EntryKind.OPENING,
        memo=f"Opening capital account balances for {len({r.member.pk for r in rows})} member(s)",
        lines=lines,
        user=user,
    )
    return created
