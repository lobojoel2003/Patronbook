import random
from decimal import Decimal
from fractions import Fraction

import pytest

from patronbook.patronage.engine import (
    AllocationError,
    Patronage,
    Policy,
    Tranche,
    allocate,
    apply_losses,
    patronage_shares,
)


def rows(*hours):
    return [Patronage(member_id=i + 1, hours=Decimal(h)) for i, h in enumerate(hours)]


def test_split_and_cash_example():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=10_000_001,
        patronage=rows("1800", "1200.5", "333.33"),
        policy=Policy(individual_bp=6000, cash_bp=2000, retention_years=5),
    )
    assert result.individual_pool_cents == 6_000_001
    assert result.collective_cents == 4_000_000
    assert sum(m.allocated_cents for m in result.members) == result.individual_pool_cents
    for m in result.members:
        assert m.cash_cents + m.retained_cents == m.allocated_cents
        assert m.cash_cents * 10_000 >= m.allocated_cents * 2000  # never below 20%
        assert m.due_year == 2030
    assert result.due_year == 2030
    assert result.total_allocated_cents == 6_000_001


def test_cash_rounds_up_to_protect_the_minimum():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=101,
        patronage=rows("1"),
        policy=Policy(individual_bp=10_000, cash_bp=2000, retention_years=3),
    )
    member = result.members[0]
    assert member.allocated_cents == 101
    assert member.cash_cents == 21  # 20.2 rounds up
    assert member.retained_cents == 80


def test_all_cash_has_no_due_year():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=1000,
        patronage=rows("1", "1"),
        policy=Policy(individual_bp=10_000, cash_bp=10_000, retention_years=5),
    )
    assert all(m.retained_cents == 0 and m.due_year is None for m in result.members)


def test_wages_and_blended_basis():
    patronage = [
        Patronage(member_id=1, hours=Decimal("100"), wages_cents=300_000),
        Patronage(member_id=2, hours=Decimal("100"), wages_cents=100_000),
    ]
    shares = patronage_shares(patronage, hours_weight_bp=0)
    assert shares == {1: Fraction(3, 4), 2: Fraction(1, 4)}
    blended = patronage_shares(patronage, hours_weight_bp=5000)
    assert blended == {1: Fraction(5, 8), 2: Fraction(3, 8)}
    assert sum(blended.values()) == 1


def test_loss_is_allocated_without_cash():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=-50_000,
        patronage=rows("10", "30"),
        policy=Policy(individual_bp=6000, cash_bp=2000, retention_years=5),
    )
    assert result.is_loss
    assert result.individual_pool_cents == -30_000
    assert result.collective_cents == -20_000
    assert [m.allocated_cents for m in result.members] == [-7_500, -22_500]
    assert all(m.cash_cents == 0 and m.due_year is None for m in result.members)
    assert result.due_year is None


def test_zero_pool_needs_no_patronage():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=0,
        patronage=[],
        policy=Policy(individual_bp=6000, cash_bp=2000, retention_years=5),
    )
    assert result.members == [] and result.collective_cents == 0


def test_members_with_no_hours_get_nothing():
    result = allocate(
        fiscal_year=2025,
        net_margin_cents=1_000,
        patronage=rows("10", "0"),
        policy=Policy(individual_bp=10_000, cash_bp=2000, retention_years=5),
    )
    assert [m.member_id for m in result.members] == [1]
    assert result.for_member(2) is None
    assert result.for_member(1).allocated_cents == 1_000


@pytest.mark.parametrize(
    ("patronage", "message"),
    [
        (rows("0", "0"), "No hours"),
        ([Patronage(1, Decimal("1")), Patronage(1, Decimal("2"))], "more than once"),
        ([Patronage(1, Decimal("-1"))], "negative"),
    ],
)
def test_bad_input(patronage, message):
    with pytest.raises(AllocationError, match=message):
        allocate(
            fiscal_year=2025,
            net_margin_cents=1000,
            patronage=patronage,
            policy=Policy(individual_bp=6000, cash_bp=2000, retention_years=5),
        )


def test_no_wages_for_wage_basis():
    with pytest.raises(AllocationError, match="No wages"):
        patronage_shares(rows("1"), hours_weight_bp=0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"individual_bp": 10_001, "cash_bp": 0, "retention_years": 1},
        {"individual_bp": 0, "cash_bp": -1, "retention_years": 1},
        {"individual_bp": 0, "cash_bp": 0, "retention_years": -1},
    ],
)
def test_policy_validation(kwargs):
    with pytest.raises(AllocationError):
        Policy(**kwargs)


def test_randomised_allocations_always_reconcile():
    rng = random.Random(42)
    for _ in range(300):
        n = rng.randint(1, 40)
        patronage = [
            Patronage(
                member_id=i,
                hours=Decimal(rng.randint(0, 250_000)) / 100,
                wages_cents=rng.randint(0, 9_000_000),
            )
            for i in range(1, n + 1)
        ]
        if not any(p.hours for p in patronage) or not any(p.wages_cents for p in patronage):
            continue
        net = rng.randint(-5_000_000, 50_000_000)
        policy = Policy(
            individual_bp=rng.randint(0, 10_000),
            cash_bp=rng.randint(0, 10_000),
            retention_years=rng.randint(0, 10),
            hours_weight_bp=rng.choice([0, 2_500, 5_000, 10_000]),
        )
        result = allocate(
            fiscal_year=2025, net_margin_cents=net, patronage=patronage, policy=policy
        )
        assert result.individual_pool_cents + result.collective_cents == net
        assert result.total_allocated_cents == result.individual_pool_cents
        for m in result.members:
            assert m.cash_cents + m.retained_cents == m.allocated_cents
            if m.allocated_cents > 0:
                assert 0 <= m.cash_cents <= m.allocated_cents
                assert m.cash_cents * 10_000 >= m.allocated_cents * policy.cash_bp


def test_losses_reduce_soonest_tranches_first():
    tranches = [
        Tranche(key=1, fiscal_year=2020, due_year=2025, retained_cents=1_000),
        Tranche(key=2, fiscal_year=2021, due_year=2026, retained_cents=2_000, redeemed_cents=500),
        Tranche(key=3, fiscal_year=2022, due_year=None, retained_cents=-1_200),
        Tranche(key=4, fiscal_year=2023, due_year=2028, retained_cents=3_000),
    ]
    positives, unabsorbed = apply_losses(tranches)
    by_key = {t.key: t for t in positives}
    assert by_key[1].outstanding_cents == 0
    assert by_key[2].outstanding_cents == 1_300
    assert by_key[4].outstanding_cents == 3_000
    assert unabsorbed == 0


def test_losses_beyond_balances_leave_a_deficit():
    tranches = [
        Tranche(key=1, fiscal_year=2020, due_year=2025, retained_cents=500),
        Tranche(key=2, fiscal_year=2021, due_year=None, retained_cents=-800),
    ]
    positives, unabsorbed = apply_losses(tranches)
    assert positives[0].outstanding_cents == 0
    assert unabsorbed == -300
