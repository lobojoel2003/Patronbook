import csv
import datetime as dt
import io

from patronbook.coop.models import NoticeType
from patronbook.ledger.exports import QUICKBOOKS_HEADERS, XERO_HEADERS, quickbooks_csv, xero_csv
from patronbook.ledger.models import JournalEntry
from patronbook.patronage import services
from patronbook.patronage.models import Scenario
from patronbook.patronage.tax import form_1099_patr_csv, form_1099_patr_rows


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_quickbooks_export_balances(paid_year):
    data = rows(quickbooks_csv(JournalEntry.objects.all()))
    assert list(data[0]) == QUICKBOOKS_HEADERS
    for number in {r["Journal No"] for r in data}:
        lines = [r for r in data if r["Journal No"] == number]
        debits = sum(float(r["Debits"] or 0) for r in lines)
        credits = sum(float(r["Credits"] or 0) for r in lines)
        assert round(debits - credits, 2) == 0
    allocation = [r for r in data if r["Memo"].startswith("FY2025 patronage allocation")]
    assert allocation[0]["Journal Date"] == "12/31/2025"
    assert allocation[0]["Account"] == "Retained Earnings"
    assert {r["Name"] for r in allocation if r["Name"]} == {
        "Ana Alvarez",
        "Ben Brooks",
        "Cleo Chen",
    }


def test_quickbooks_summarized(paid_year):
    data = rows(quickbooks_csv(JournalEntry.objects.all(), summarize=True))
    assert all(r["Name"] == "" for r in data)
    allocation_lines = [r for r in data if r["Memo"].startswith("FY2025 patronage allocation")]
    assert len(allocation_lines) == 4  # net margin, collective, capital, payable


def test_xero_export(paid_year, coop):
    coop.export_date_format = "%Y-%m-%d"
    coop.save()
    data = rows(xero_csv(JournalEntry.objects.all()))
    assert list(data[0]) == XERO_HEADERS
    assert round(sum(float(r["*Amount"]) for r in data), 2) == 0
    assert data[0]["*Date"].count("-") == 2
    assert {r["*TaxRate"] for r in data} == {"Tax Exempt"}
    member_lines = [r for r in data if r["TrackingName1"] == "Member"]
    assert member_lines and all(r["TrackingOption1"] for r in member_lines)
    assert {r["*AccountCode"] for r in data} >= {"960", "961", "965", "815", "090"}


def test_xero_summarized_accepts_a_list(paid_year):
    data = rows(xero_csv(list(JournalEntry.objects.all()), summarize=True))
    assert all(r["TrackingOption1"] == "" for r in data)


def test_1099_patr_box1_for_qualified_notices(paid_year, members):
    form_rows = form_1099_patr_rows(2026)
    assert len(form_rows) == 3
    ana = next(r for r in form_rows if r.member == members[0])
    allocation = paid_year.allocations.get(member=members[0])
    assert ana.box1_cents == allocation.allocated_cents
    assert ana.box5_cents == 0
    assert ana.meets_threshold
    assert ana.missing == ["TIN", "address"]
    assert form_1099_patr_rows(2025) == []


def test_1099_patr_nonqualified_and_redemptions(fiscal_year, members):
    fiscal_year.notice_type = NoticeType.NONQUALIFIED
    fiscal_year.save()
    low = Scenario.objects.create(
        fiscal_year=fiscal_year, label="D", individual_bp=6000, cash_bp=1000, retention_years=1
    )
    services.adopt_scenario(fiscal_year, low, decided_on=dt.date(2026, 2, 1))
    services.record_cash_payment(fiscal_year, paid_on=dt.date(2026, 3, 1))
    allocation = fiscal_year.allocations.get(member=members[0])
    ana = next(r for r in form_1099_patr_rows(2026) if r.member == members[0])
    assert ana.box1_cents == allocation.cash_cents  # only the cash, not the held part

    services.record_redemptions([(allocation, 50_000)], paid_on=dt.date(2027, 1, 15))
    rows_2027 = form_1099_patr_rows(2027)
    assert [(r.member, r.box1_cents, r.box5_cents) for r in rows_2027] == [(members[0], 0, 50_000)]


def test_1099_patr_csv(paid_year, members):
    members[0].tin = "123-45-6789"
    members[0].street, members[0].city, members[0].postal_code = "1 A St", "Town", "97000"
    members[0].save()
    data = rows(form_1099_patr_csv(2026))
    assert data[0]["Payer TIN"] == "12-3456789"
    ana = next(r for r in data if r["Recipient name"] == "Ana Alvarez")
    assert ana["Recipient TIN"] == "123-45-6789"
    assert ana["Missing information"] == ""
    assert ana["File required ($10 or more)"] == "Yes"
    assert ana["Account number"] == "M-001"
