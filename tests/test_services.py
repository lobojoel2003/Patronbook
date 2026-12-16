import datetime as dt
from decimal import Decimal

import pytest

from patronbook.coop.models import Cooperative, NoticeType, PatronageBasis
from patronbook.ledger.models import AccountRole, EntryKind, JournalEntry
from patronbook.ledger.services import (
    account_balance,
    ledger_is_balanced,
    member_capital_balances,
    member_payable_balances,
)
from patronbook.patronage import services
from patronbook.patronage.engine import AllocationError
from patronbook.patronage.models import FiscalYear, MemberAllocation, PatronageRecord, Scenario
from patronbook.patronage.services import WorkflowError


def assert_ledger_matches_capital_accounts():
    assert ledger_is_balanced()
    ledger = member_capital_balances()
    for account in services.all_capital_accounts():
        assert ledger.get(account.member.pk, 0) == account.held_cents


def test_create_fiscal_year_defaults(coop):
    fy = services.create_fiscal_year(2025)
    assert (fy.start_date, fy.end_date) == (dt.date(2025, 1, 1), dt.date(2025, 12, 31))
    assert [s.label for s in fy.scenarios.all()] == ["A", "B", "C"]
    assert [(s.individual_bp, s.cash_bp) for s in fy.scenarios.all()] == [
        (6000, 2000),
        (6000, 3000),
        (7000, 2000),
    ]
    assert fy.payment_deadline == dt.date(2026, 9, 15)
    assert fy.status == "draft" and fy.status_label == "Open for decision"
    assert str(fy) == "FY2025" and fy.get_absolute_url() == "/years/2025/"
    with pytest.raises(WorkflowError):
        services.create_fiscal_year(2025)


def test_fiscal_year_dates_for_non_calendar_years(coop):
    coop.fiscal_year_end_month, coop.fiscal_year_end_day = 6, 30
    coop.save()
    assert services.fiscal_year_dates(coop, 2026) == (dt.date(2025, 7, 1), dt.date(2026, 6, 30))
    coop.fiscal_year_end_month, coop.fiscal_year_end_day = 2, 31
    coop.save()
    assert services.fiscal_year_dates(coop, 2024) == (dt.date(2023, 3, 1), dt.date(2024, 2, 29))
    coop.fiscal_year_end_month, coop.fiscal_year_end_day = 9, 15
    coop.save()
    assert services.fiscal_year_dates(coop, 2026) == (dt.date(2025, 9, 16), dt.date(2026, 9, 15))


def test_default_scenarios_deduplicate_at_the_edges(coop):
    coop.default_individual_bp = 10_000
    coop.default_cash_bp = 10_000
    coop.save()
    assert len(services.default_scenarios(coop)) == 1


def test_blended_basis_is_copied_from_settings(coop):
    coop.default_basis = PatronageBasis.BLEND
    coop.default_hours_weight_bp = 2500
    coop.save()
    assert services.create_fiscal_year(2024).hours_weight_bp == 2500
    coop.default_basis = PatronageBasis.WAGES
    coop.save()
    assert services.create_fiscal_year(2023).hours_weight_bp == 0


def test_compare_scenarios(fiscal_year):
    results = services.compare_scenarios(fiscal_year)
    assert len(results) == 3
    assert all(r.allocation for r in results)
    assert results[0].allocation.individual_pool_cents == 6_000_001


def test_compare_reports_errors_and_warnings(fiscal_year):
    Scenario.objects.create(
        fiscal_year=fiscal_year, label="D", individual_bp=6000, cash_bp=1000, retention_years=5
    )
    results = {r.scenario.label: r for r in services.compare_scenarios(fiscal_year)}
    assert "20%" in results["D"].warnings[0]
    fiscal_year.net_margin_cents = None
    fiscal_year.save()
    assert all("net margin" in r.error for r in services.compare_scenarios(fiscal_year))


def test_adopt_posts_balanced_allocation(adopted_year, members):
    fy = adopted_year
    assert fy.is_adopted and fy.status == "adopted"
    allocations = list(fy.allocations.all())
    assert len(allocations) == 3
    assert sum(a.allocated_cents for a in allocations) == 6_000_001
    assert all(a.due_year == 2030 for a in allocations)
    assert account_balance(AccountRole.COLLECTIVE_RESERVE) == 4_000_000
    assert account_balance(AccountRole.NET_MARGIN) == -10_000_001
    assert account_balance(AccountRole.PATRONAGE_PAYABLE) == sum(a.cash_cents for a in allocations)
    entry = fy.allocation_entry
    assert entry.kind == EntryKind.ALLOCATION and entry.fiscal_year == 2025
    assert entry.date == fy.end_date
    assert sum(a.share_ppm for a in allocations) in range(999_998, 1_000_003)
    assert allocations[0].share_percent > 0
    assert_ledger_matches_capital_accounts()


def test_adopt_refuses_twice_and_foreign_options(adopted_year, coop):
    with pytest.raises(WorkflowError, match="already"):
        services.adopt_scenario(
            adopted_year, adopted_year.adopted_scenario, decided_on=dt.date(2026, 2, 1)
        )
    other = services.create_fiscal_year(2024, net_margin_cents=100)
    with pytest.raises(WorkflowError, match="different year"):
        services.adopt_scenario(
            other, adopted_year.scenarios.first(), decided_on=dt.date(2025, 1, 1)
        )


def test_adopt_enforces_minimum_cash_for_qualified_notices(fiscal_year):
    low = Scenario.objects.create(
        fiscal_year=fiscal_year, label="D", individual_bp=6000, cash_bp=1500, retention_years=5
    )
    with pytest.raises(WorkflowError, match="20%"):
        services.adopt_scenario(fiscal_year, low, decided_on=dt.date(2026, 2, 1))
    fiscal_year.notice_type = NoticeType.NONQUALIFIED
    fiscal_year.save()
    services.adopt_scenario(fiscal_year, low, decided_on=dt.date(2026, 2, 1))
    assert fiscal_year.allocations.first().notice_type == NoticeType.NONQUALIFIED


def test_adopt_with_zero_margin_posts_nothing(fiscal_year):
    fiscal_year.net_margin_cents = 0
    fiscal_year.save()
    fy = services.adopt_scenario(
        fiscal_year, fiscal_year.scenarios.first(), decided_on=dt.date(2026, 2, 1)
    )
    assert fy.allocation_entry is None and fy.is_adopted
    assert not JournalEntry.objects.exists()


def test_adopt_without_patronage_fails(coop):
    fy = services.create_fiscal_year(2025, net_margin_cents=100_000)
    with pytest.raises(AllocationError):
        services.adopt_scenario(fy, fy.scenarios.first(), decided_on=dt.date(2026, 1, 1))
    assert not fy.allocations.exists()


def test_reopen_reverses_and_clears(adopted_year):
    fy = services.reopen_fiscal_year(adopted_year, on=dt.date(2026, 2, 2))
    assert not fy.is_adopted
    assert not fy.allocations.exists()
    assert account_balance(AccountRole.COLLECTIVE_RESERVE) == 0
    assert JournalEntry.objects.filter(kind=EntryKind.REVERSAL).count() == 1
    with pytest.raises(WorkflowError, match="still open"):
        services.reopen_fiscal_year(fy, on=dt.date(2026, 2, 2))
    # It can be decided again afterwards.
    services.adopt_scenario(fy, fy.scenarios.get(label="B"), decided_on=dt.date(2026, 2, 3))
    assert_ledger_matches_capital_accounts()


def test_cash_payment(adopted_year):
    with pytest.raises(WorkflowError, match="before the year"):
        services.record_cash_payment(adopted_year, paid_on=dt.date(2025, 6, 1))
    fy = services.record_cash_payment(adopted_year, paid_on=dt.date(2026, 3, 1))
    assert fy.is_paid and fy.status == "paid"
    assert account_balance(AccountRole.PATRONAGE_PAYABLE) == 0
    assert member_payable_balances() == {a.member_id: 0 for a in fy.allocations.all()}
    cash = sum(a.cash_cents for a in fy.allocations.all())
    assert account_balance(AccountRole.CASH) == -cash
    with pytest.raises(WorkflowError, match="already"):
        services.record_cash_payment(fy, paid_on=dt.date(2026, 3, 2))
    with pytest.raises(WorkflowError, match="cannot be reopened"):
        services.reopen_fiscal_year(fy, on=dt.date(2026, 3, 2))


def test_cash_payment_requires_decision(fiscal_year):
    with pytest.raises(WorkflowError, match="Decide"):
        services.record_cash_payment(fiscal_year, paid_on=dt.date(2026, 3, 1))


def test_capital_account_and_redemptions(paid_year, members):
    ana = members[0]
    account = services.capital_account(ana)
    tranche = account.tranches[0]
    assert account.held_cents == tranche.allocation.retained_cents
    assert account.schedule() == [(2030, tranche.allocation.retained_cents)]
    assert account.next_payout == tranche
    assert account.tranche_for(-1) is None

    services.record_redemptions([(tranche.allocation, 100_000)], paid_on=dt.date(2027, 1, 5))
    account = services.capital_account(ana)
    assert account.held_cents == tranche.allocation.retained_cents - 100_000
    assert_ledger_matches_capital_accounts()

    with pytest.raises(WorkflowError, match="cannot pay out"):
        services.record_redemptions(
            [(tranche.allocation, account.held_cents + 1)], paid_on=dt.date(2027, 1, 6)
        )
    with pytest.raises(WorkflowError, match="cannot pay out"):  # two halves that overdraw
        services.record_redemptions(
            [(tranche.allocation, account.held_cents), (tranche.allocation, 1)],
            paid_on=dt.date(2027, 1, 6),
        )
    with pytest.raises(WorkflowError, match="more than zero"):
        services.record_redemptions([(tranche.allocation, 0)], paid_on=dt.date(2027, 1, 6))
    with pytest.raises(WorkflowError, match="at least one"):
        services.record_redemptions([], paid_on=dt.date(2027, 1, 6))

    with pytest.raises(WorkflowError, match="Payouts were made"):
        paid_year.cash_paid_on = None  # pretend, to reach the redemption check
        paid_year.save()
        services.reopen_fiscal_year(paid_year, on=dt.date(2027, 1, 7))


def test_payouts_due_and_schedule(paid_year):
    assert services.payouts_due(2029) == []
    due = services.payouts_due(2030)
    assert len(due) == 3
    total = sum(d.tranche.outstanding_cents for d in due)
    assert services.payout_schedule() == [(2030, total)]
    services.record_redemptions(
        [(d.tranche.allocation, d.tranche.outstanding_cents) for d in due],
        paid_on=dt.date(2030, 6, 30),
    )
    assert services.payouts_due(2030) == []
    assert account_balance(AccountRole.MEMBER_CAPITAL) == 0
    assert_ledger_matches_capital_accounts()


def test_loss_year_reduces_held_balances(paid_year, members):
    fy = services.create_fiscal_year(2026, net_margin_cents=-300_000)
    for member in members[:2]:
        PatronageRecord.objects.create(
            fiscal_year=fy, member=member, hours=Decimal("100"), source="manual"
        )
    services.adopt_scenario(fy, fy.scenarios.get(label="A"), decided_on=dt.date(2027, 2, 1))
    ana = services.capital_account(members[0])
    original = ana.tranches[0].allocation.retained_cents
    assert ana.held_cents == original - 90_000
    assert ana.tranches[0].loss_applied_cents == 90_000
    assert_ledger_matches_capital_accounts()
    # Paying out more than what remains after the loss is refused.
    with pytest.raises(WorkflowError):
        services.record_redemptions(
            [(ana.tranches[0].allocation, original)], paid_on=dt.date(2030, 1, 1)
        )


def test_opening_balances(coop, members):
    rows = [
        services.OpeningBalance(member=members[0], year=2020, retained_cents=50_000, due_year=2025),
        services.OpeningBalance(member=members[1], year=2020, retained_cents=25_000, due_year=None),
        services.OpeningBalance(
            member=members[0], year=2021, retained_cents=10_000, due_year=2026, cash_cents=2_500
        ),
    ]
    created = services.record_opening_balances(rows, as_of=dt.date(2021, 12, 31))
    assert len(created) == 3
    fy = FiscalYear.objects.get(year=2020)
    assert fy.is_historical and fy.status == "historical" and fy.is_adopted
    assert account_balance(AccountRole.MEMBER_CAPITAL) == 85_000
    assert account_balance(AccountRole.OPENING_BALANCE) == -85_000
    assert MemberAllocation.objects.get(fiscal_year__year=2021).allocated_cents == 12_500
    assert services.payout_schedule() == [(0, 25_000), (2025, 50_000), (2026, 10_000)]
    assert_ledger_matches_capital_accounts()

    with pytest.raises(WorkflowError, match="already has"):
        services.record_opening_balances([rows[0]], as_of=dt.date(2021, 12, 31))
    with pytest.raises(WorkflowError, match="more than zero"):
        services.record_opening_balances(
            [services.OpeningBalance(members[2], 2020, 0, 2025)], as_of=dt.date(2021, 12, 31)
        )
    with pytest.raises(WorkflowError, match="no opening"):
        services.record_opening_balances([], as_of=dt.date(2021, 12, 31))
    with pytest.raises(WorkflowError, match="cannot be reopened"):
        services.reopen_fiscal_year(fy, on=dt.date(2022, 1, 1))
    with pytest.raises(WorkflowError, match="Decide"):
        services.record_cash_payment(fy, paid_on=dt.date(2022, 1, 1))


def test_opening_balances_refuse_managed_years(fiscal_year, members):
    with pytest.raises(WorkflowError, match="managed in Patronbook"):
        services.record_opening_balances(
            [services.OpeningBalance(members[0], 2025, 100, 2030)], as_of=dt.date(2025, 1, 1)
        )


def test_editing_locked_years_is_refused(adopted_year):
    with pytest.raises(WorkflowError):
        services.ensure_editable(adopted_year)


def test_next_scenario_label(fiscal_year):
    assert services.next_scenario_label(fiscal_year) == "D"
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        Scenario.objects.create(
            fiscal_year=fiscal_year, label=letter, individual_bp=1, cash_bp=1, retention_years=1
        )
    with pytest.raises(WorkflowError):
        services.next_scenario_label(fiscal_year)


def test_cooperative_singleton(db):
    first = Cooperative.load()
    second = Cooperative(name="Other")
    second.save()
    assert first.pk == second.pk == 1
    assert Cooperative.objects.count() == 1
    assert Cooperative.load().name == "Other"
    assert "individual" in Cooperative.load().default_split_label
