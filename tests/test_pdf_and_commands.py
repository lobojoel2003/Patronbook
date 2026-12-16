import datetime as dt

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from patronbook.coop.models import Member, NoticeType
from patronbook.ledger.services import ledger_is_balanced, member_capital_balances
from patronbook.patronage import services
from patronbook.patronage.models import FiscalYear
from patronbook.patronage.views import comparison_context
from patronbook.statements.builder import build_statement, statement_years
from patronbook.statements.pdf import comparison_pdf, statement_pdf
from patronbook.version import BuildInfo, build_info


def test_statement_builder(paid_year, members):
    statement = build_statement(members[0], paid_year)
    allocation = statement.allocation
    assert allocation is not None
    assert statement.held_cents == allocation.retained_cents
    assert statement.this_year_held_cents == allocation.retained_cents
    assert statement.year_pool_cents == 6_000_001
    assert statement.year_collective_cents == 4_000_000
    assert statement.cash_status.startswith("Paid")
    assert statement.total_cash_received_cents == allocation.cash_cents
    assert statement.is_qualified
    assert statement.history[0].status == "Held"
    assert statement_years(members[0]) == [paid_year]


def test_statement_cash_status_before_payment(adopted_year, members):
    statement = build_statement(members[0], adopted_year)
    assert statement.cash_status.startswith("Due by")


def test_statement_pdf(paid_year, members):
    pdf = statement_pdf(build_statement(members[0], paid_year))
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_statement_pdf_without_allocation_and_nonqualified(fiscal_year, members):
    assert statement_pdf(build_statement(members[0], None)).startswith(b"%PDF")
    fiscal_year.notice_type = NoticeType.NONQUALIFIED
    fiscal_year.save()
    services.adopt_scenario(
        fiscal_year, fiscal_year.scenarios.first(), decided_on=dt.date(2026, 1, 2)
    )
    statement = build_statement(members[0], fiscal_year)
    assert not statement.is_qualified
    assert statement_pdf(statement).startswith(b"%PDF")


def test_comparison_pdf(fiscal_year):
    pdf = comparison_pdf(comparison_context(fiscal_year))
    assert pdf.startswith(b"%PDF")


def test_comparison_pdf_with_no_valid_options(coop):
    fy = services.create_fiscal_year(2025, net_margin_cents=100_000)
    assert comparison_pdf(comparison_context(fy)).startswith(b"%PDF")


def test_seed_demo_builds_a_consistent_history(db):
    call_command("seed_demo", password="demo-pass")
    assert Member.objects.count() == 14
    assert FiscalYear.objects.filter(is_historical=False).count() == 6
    assert ledger_is_balanced()
    ledger = member_capital_balances()
    for account in services.all_capital_accounts():
        assert ledger.get(account.member.pk, 0) == account.held_cents
    with pytest.raises(CommandError):
        call_command("seed_demo")
    call_command("seed_demo", reset=True)
    assert Member.objects.count() == 14
    assert ledger_is_balanced()


def test_build_info(monkeypatch):
    monkeypatch.setenv("PATRONBOOK_BUILD", "42")
    monkeypatch.setenv("PATRONBOOK_COMMIT", "abcdef1234567")
    info = build_info()
    assert info.label.endswith("build 42 · abcdef1")
    assert BuildInfo("1.0.0", "", "").label == "v1.0.0"
