"""The allocation arithmetic, kept free of Django so it is easy to read and test.

Given the year's net margin and each member's patronage, an allocation policy decides:

* how much of the margin goes to the collective reserve and how much to members;
* how each member's share is measured (hours, wages, or a blend);
* how much of each member's allocation is paid in cash now; and
* how many years the rest is held in their internal capital account.

All arithmetic is exact (``fractions.Fraction``). Rounding happens exactly twice:

1. The individual pool is rounded half-up to the cent; the collective reserve gets the
   rest, so the two always add back to the net margin.
2. The pool is apportioned to members by the largest-remainder method, so member
   allocations add back to the pool to the cent.

Each member's cash portion is rounded *up* to the cent so nobody is ever paid less than
the stated percentage, which matters for the 20% minimum on qualified notices.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from patronbook.money import BP_PER_WHOLE, apportion, round_half_up


class AllocationError(ValueError):
    """The inputs cannot produce an allocation (for example, nobody has any patronage)."""


@dataclass(frozen=True)
class Patronage:
    member_id: int
    hours: Decimal = Decimal("0")
    wages_cents: int = 0


@dataclass(frozen=True)
class Policy:
    individual_bp: int
    cash_bp: int
    retention_years: int
    hours_weight_bp: int = BP_PER_WHOLE  # 10000 = hours only, 0 = wages only

    def __post_init__(self) -> None:
        for name in ("individual_bp", "cash_bp", "hours_weight_bp"):
            value = getattr(self, name)
            if not 0 <= value <= BP_PER_WHOLE:
                raise AllocationError(f"{name} must be between 0 and {BP_PER_WHOLE}.")
        if self.retention_years < 0:
            raise AllocationError("retention_years cannot be negative.")


@dataclass(frozen=True)
class MemberShare:
    member_id: int
    hours: Decimal
    wages_cents: int
    share: Fraction
    allocated_cents: int
    cash_cents: int
    retained_cents: int
    due_year: int | None

    @property
    def share_ppm(self) -> int:
        return round_half_up(self.share * 1_000_000)


@dataclass(frozen=True)
class Allocation:
    fiscal_year: int
    net_margin_cents: int
    policy: Policy
    individual_pool_cents: int
    collective_cents: int
    members: list[MemberShare] = field(default_factory=list)

    @property
    def total_cash_cents(self) -> int:
        return sum(m.cash_cents for m in self.members)

    @property
    def total_retained_cents(self) -> int:
        return sum(m.retained_cents for m in self.members)

    @property
    def total_allocated_cents(self) -> int:
        return sum(m.allocated_cents for m in self.members)

    @property
    def due_year(self) -> int | None:
        if self.net_margin_cents <= 0:
            return None
        return self.fiscal_year + self.policy.retention_years

    @property
    def is_loss(self) -> bool:
        return self.net_margin_cents < 0

    def for_member(self, member_id: int) -> MemberShare | None:
        for share in self.members:
            if share.member_id == member_id:
                return share
        return None


def patronage_shares(rows: list[Patronage], hours_weight_bp: int) -> dict[int, Fraction]:
    """Each member's exact share of patronage; the shares add up to one."""
    total_hours = sum((Fraction(r.hours) for r in rows), Fraction(0))
    total_wages = sum((Fraction(r.wages_cents) for r in rows), Fraction(0))
    w_hours = Fraction(hours_weight_bp, BP_PER_WHOLE)
    w_wages = 1 - w_hours
    if w_hours and total_hours <= 0:
        raise AllocationError("No hours are recorded for this year.")
    if w_wages and total_wages <= 0:
        raise AllocationError("No wages are recorded for this year.")
    shares: dict[int, Fraction] = {}
    for row in rows:
        share = Fraction(0)
        if w_hours:
            share += w_hours * Fraction(row.hours) / total_hours
        if w_wages:
            share += w_wages * Fraction(row.wages_cents) / total_wages
        shares[row.member_id] = share
    return shares


def allocate(
    *,
    fiscal_year: int,
    net_margin_cents: int,
    patronage: list[Patronage],
    policy: Policy,
) -> Allocation:
    """Allocate a year's net margin. A negative margin allocates a loss (no cash)."""
    rows = sorted(patronage, key=lambda r: r.member_id)
    if len({r.member_id for r in rows}) != len(rows):
        raise AllocationError("A member appears more than once.")
    if any(r.hours < 0 or r.wages_cents < 0 for r in rows):
        raise AllocationError("Hours and wages cannot be negative.")

    individual_pool = round_half_up(
        Fraction(net_margin_cents) * Fraction(policy.individual_bp, BP_PER_WHOLE)
    )
    collective = net_margin_cents - individual_pool

    if individual_pool == 0:
        return Allocation(
            fiscal_year=fiscal_year,
            net_margin_cents=net_margin_cents,
            policy=policy,
            individual_pool_cents=0,
            collective_cents=collective,
            members=[],
        )

    shares = patronage_shares(rows, policy.hours_weight_bp)
    eligible = [r for r in rows if shares[r.member_id] > 0]
    amounts = apportion(individual_pool, [shares[r.member_id] for r in eligible])

    due_year = fiscal_year + policy.retention_years
    members: list[MemberShare] = []
    for row, allocated in zip(eligible, amounts, strict=True):
        if allocated > 0:
            cash = math.ceil(Fraction(allocated) * Fraction(policy.cash_bp, BP_PER_WHOLE))
            cash = min(cash, allocated)
            retained = allocated - cash
            row_due = due_year if retained > 0 else None
        else:
            cash = 0
            retained = allocated
            row_due = None
        members.append(
            MemberShare(
                member_id=row.member_id,
                hours=row.hours,
                wages_cents=row.wages_cents,
                share=shares[row.member_id],
                allocated_cents=allocated,
                cash_cents=cash,
                retained_cents=retained,
                due_year=row_due,
            )
        )

    return Allocation(
        fiscal_year=fiscal_year,
        net_margin_cents=net_margin_cents,
        policy=policy,
        individual_pool_cents=individual_pool,
        collective_cents=collective,
        members=members,
    )


@dataclass
class Tranche:
    """One year's retained allocation for one member, as it stands today."""

    key: int
    fiscal_year: int
    due_year: int | None
    retained_cents: int
    redeemed_cents: int = 0
    loss_applied_cents: int = 0

    @property
    def outstanding_cents(self) -> int:
        return self.retained_cents - self.redeemed_cents - self.loss_applied_cents


def apply_losses(tranches: list[Tranche]) -> tuple[list[Tranche], int]:
    """Charge loss allocations against the retained amounts due soonest.

    A loss reduces what the member will be paid back, starting with the amount due
    first. Returns the positive tranches with ``loss_applied_cents`` filled in, and any loss
    left over once every retained amount is used up (a deficit, reported as negative).
    """
    positives = sorted(
        (t for t in tranches if t.retained_cents > 0),
        key=lambda t: (t.due_year or 0, t.fiscal_year, t.key),
    )
    for t in positives:
        t.loss_applied_cents = 0
    losses = sorted((t for t in tranches if t.retained_cents < 0), key=lambda t: t.fiscal_year)
    unabsorbed = 0
    for loss in losses:
        remaining = -loss.retained_cents
        for t in positives:
            if remaining == 0:
                break
            room = t.outstanding_cents
            if room <= 0:
                continue
            take = min(room, remaining)
            t.loss_applied_cents += take
            remaining -= take
        unabsorbed += remaining
    return positives, -unabsorbed
