import datetime as dt
import io
import zipfile

import pytest
from django.core import mail

from patronbook.coop.models import Cooperative, Member
from patronbook.ledger.models import AccountRole, JournalEntry, LedgerAccount
from patronbook.ledger.services import account_balance
from patronbook.patronage.models import FiscalYear, ImportBatch, PatronageRecord, Scenario


def test_login_required(client, db):
    response = client.get("/")
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]
    assert client.get("/accounts/login/").status_code == 200


def test_healthz(client, db):
    data = client.get("/healthz").json()
    assert data["status"] == "ok" and data["version"]


def test_staff_pages_render(staff_client, paid_year, members):
    m = members[0].pk
    urls = [
        "/",
        "/members/",
        "/members/?q=ana&status=active",
        "/members/new/",
        f"/members/{m}/",
        f"/members/{m}/edit/",
        f"/members/{m}/statement/",
        f"/members/{m}/statement/2025/",
        f"/members/{m}/capital.json",
        "/years/",
        "/years/new/",
        "/years/2025/",
        "/years/2025/patronage/",
        "/years/2025/options/",
        "/years/2025/compare/",
        "/payouts/",
        "/payouts/?through_year=2030",
        "/opening-balances/",
        "/ledger/",
        "/ledger/?kind=allocation&year=2025",
        f"/ledger/{JournalEntry.objects.first().pk}/",
        "/ledger/trial-balance/",
        "/ledger/trial-balance/?as_of=2026-01-01",
        "/exports/",
        "/exports/?tax_year=2026",
        "/settings/",
    ]
    for url in urls:
        response = staff_client.get(url)
        assert response.status_code == 200, url


def test_downloads(staff_client, paid_year, members):
    m = members[0].pk
    for url, kind in [
        (f"/members/{m}/statement.pdf", "application/pdf"),
        (f"/members/{m}/statement/2025.pdf", "application/pdf"),
        ("/years/2025/compare.pdf", "application/pdf"),
        ("/years/2025/allocations.csv", "text/csv"),
        ("/exports/quickbooks.csv?year=2025&summarize=1", "text/csv"),
        ("/exports/xero.csv?from=2026-01-01&to=2026-12-31", "text/csv"),
        ("/exports/xero.csv?from=bad", "text/csv"),
        ("/exports/1099-patr/2026.csv", "text/csv"),
        ("/exports/balances.csv", "text/csv"),
    ]:
        response = staff_client.get(url)
        assert response.status_code == 200, url
        assert response["Content-Type"].startswith(kind), url
    response = staff_client.get("/years/2025/statements.zip")
    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert names == ["FY2025/ana-alvarez.pdf", "FY2025/ben-brooks.pdf", "FY2025/cleo-chen.pdf"]


def test_members_cannot_see_staff_pages(member_client, paid_year, members):
    for url in [
        "/members/",
        "/years/",
        "/ledger/",
        "/exports/",
        f"/members/{members[1].pk}/statement/",
    ]:
        assert member_client.get(url).status_code == 403, url


def test_member_sees_only_their_statement(member_client, paid_year, members):
    response = member_client.get("/")
    assert response.status_code == 302 and response["Location"] == "/me/"
    page = member_client.get("/me/").content.decode()
    assert "Ana Alvarez" in page and "Ben Brooks" not in page
    assert "Your FY2025 patronage" in page
    assert member_client.get("/me/2025/").status_code == 200
    assert member_client.get("/me/2024/").status_code == 404
    pdf = member_client.get("/me/statement.pdf")
    assert pdf.content.startswith(b"%PDF")
    assert member_client.get("/me/2025.pdf").status_code == 200


def test_unlinked_login(client, db, coop):
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(username="loner", password="pw")
    client.force_login(user)
    assert b"isn't linked" in client.get("/me/").content
    assert client.get("/me/statement.pdf").status_code == 404


def test_statement_for_member_without_allocations(staff_client, members):
    assert staff_client.get(f"/members/{members[0].pk}/statement/").status_code == 200
    assert staff_client.get(f"/members/{members[0].pk}/statement.pdf").status_code == 200


def test_member_create_edit_and_validation(staff_client):
    response = staff_client.post(
        "/members/new/",
        {
            "name": "Dee Diaz",
            "status": "active",
            "state": "or",
            "member_number": "",
            "payroll_id": "",
        },
    )
    member = Member.objects.get(name="Dee Diaz")
    assert response.status_code == 302 and member.state == "OR"
    assert member.member_number is None and member.payroll_id is None
    response = staff_client.post(
        f"/members/{member.pk}/edit/",
        {
            "name": "Dee Diaz",
            "status": "former",
            "joined_on": "2024-01-01",
            "left_on": "2023-01-01",
        },
    )
    assert response.status_code == 200 and b"cannot be before" in response.content
    response = staff_client.post(
        f"/members/{member.pk}/edit/", {"name": "Dee Diaz", "status": "former", "tin": "123456789"}
    )
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.masked_tin == "•••-••-6789" and member.initials == "DD"


def test_member_invite(staff_client, members):
    response = staff_client.post(f"/members/{members[0].pk}/invite/")
    assert response.status_code == 302
    members[0].refresh_from_db()
    assert members[0].user is not None
    assert len(mail.outbox) == 1 and "statement" in mail.outbox[0].subject
    # Inviting again resends without creating a second login.
    staff_client.post(f"/members/{members[0].pk}/invite/")
    assert len(mail.outbox) == 2
    nobody = Member.objects.create(name="No Email")
    staff_client.post(f"/members/{nobody.pk}/invite/")
    nobody.refresh_from_db()
    assert nobody.user is None


def test_invite_refuses_username_clash(staff_client, members):
    from django.contrib.auth import get_user_model

    get_user_model().objects.create_user(username=members[1].email)
    staff_client.post(f"/members/{members[1].pk}/invite/")
    members[1].refresh_from_db()
    assert members[1].user is None


def test_settings_save(staff_client):
    data = {
        "coop-name": "Renamed Co-op",
        "coop-legal_name": "",
        "coop-ein": "98-7654321",
        "coop-street": "",
        "coop-city": "",
        "coop-state": "ca",
        "coop-postal_code": "",
        "coop-phone": "",
        "coop-contact_email": "",
        "coop-fiscal_year_end_month": "6",
        "coop-fiscal_year_end_day": "30",
        "coop-default_basis": "hours",
        "coop-default_hours_weight_bp": "50",
        "coop-default_individual_bp": "70%",
        "coop-default_cash_bp": "25",
        "coop-default_retention_years": "4",
        "coop-default_notice_type": "qualified",
        "coop-export_date_format": "%Y-%m-%d",
        "coop-xero_tax_rate": "Tax Exempt",
        "acct-TOTAL_FORMS": "6",
        "acct-INITIAL_FORMS": "6",
    }
    for i, account in enumerate(LedgerAccount.objects.all()):
        data |= {
            f"acct-{i}-id": account.pk,
            f"acct-{i}-code": account.code,
            f"acct-{i}-name": account.name,
            f"acct-{i}-external_name": f"QB {account.name}",
            f"acct-{i}-external_code": account.external_code,
        }
    response = staff_client.post("/settings/", data)
    assert response.status_code == 302
    coop = Cooperative.load()
    assert coop.name == "Renamed Co-op" and coop.default_individual_bp == 7000
    assert coop.state == "CA" and coop.default_cash_bp == 2500
    assert LedgerAccount.objects.get(role=AccountRole.CASH).external_name == "QB Operating cash"
    data["coop-default_cash_bp"] = "150"
    assert staff_client.post("/settings/", data).status_code == 200


def test_full_year_workflow_through_the_web(staff_client, members):
    response = staff_client.post("/years/new/", {"year": "2025", "net_margin_cents": "$90,000"})
    assert response.status_code == 302
    fy = FiscalYear.objects.get(year=2025)
    assert fy.net_margin_cents == 9_000_000
    assert staff_client.post("/years/new/", {"year": "2025"}).status_code == 200  # duplicate

    response = staff_client.post(
        "/years/2025/edit/",
        {
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
            "net_margin_cents": "100,000.00",
            "basis": "hours",
            "hours_weight_bp": "100",
            "notice_type": "qualified",
            "notes": "Good year",
        },
    )
    assert response.status_code == 302
    fy.refresh_from_db()
    assert fy.net_margin_cents == 10_000_000 and fy.notes == "Good year"
    bad = staff_client.post(
        "/years/2025/edit/",
        {
            "start_date": "2025-12-31",
            "end_date": "2025-01-01",
            "basis": "wages",
            "hours_weight_bp": "0",
            "notice_type": "qualified",
        },
    )
    assert b"must end after" in bad.content

    # Upload a payroll file, review it, apply it.
    upload = io.BytesIO(b"Employee ID,Name,Hours\nE001,Ana Alvarez,1000\nE002,Ben Brooks,500\n")
    upload.name = "payroll.csv"
    response = staff_client.post("/years/2025/import/", {"file": upload})
    batch = ImportBatch.objects.get()
    assert response.status_code == 302 and response["Location"] == f"/years/2025/import/{batch.pk}/"
    assert staff_client.get(response["Location"]).status_code == 200
    mapping = {
        "id_column": "Employee ID",
        "name_column": "Name",
        "hours_columns": ["Hours"],
        "replace": "on",
    }
    assert staff_client.post(response["Location"], {**mapping, "preview": "1"}).status_code == 200
    response = staff_client.post(f"/years/2025/import/{batch.pk}/", {**mapping, "apply": "1"})
    assert response.status_code == 302
    assert PatronageRecord.objects.filter(fiscal_year=fy).count() == 2

    # Add a third person by hand, then edit hours in the table.
    response = staff_client.post(
        "/years/2025/patronage/",
        {
            "add": "1",
            "add-member": members[2].pk,
            "add-hours": "250",
            "add-wages_cents": "",
            "add-included": "on",
        },
    )
    assert response.status_code == 302
    records = list(PatronageRecord.objects.filter(fiscal_year=fy).order_by("member__name"))
    formset = {"rec-TOTAL_FORMS": "3", "rec-INITIAL_FORMS": "3", "save": "1"}
    for i, r in enumerate(records):
        formset |= {
            f"rec-{i}-id": r.pk,
            f"rec-{i}-hours": str(r.hours),
            f"rec-{i}-wages_cents": "",
            f"rec-{i}-included": "on",
        }
    formset["rec-2-hours"] = "300"
    assert staff_client.post("/years/2025/patronage/", formset).status_code == 302
    assert PatronageRecord.objects.get(member=members[2]).hours == 300

    # Add, edit and delete an option.
    response = staff_client.post(
        "/years/2025/options/",
        {
            "label": "d",
            "name": "Lean year",
            "individual_bp": "50",
            "cash_bp": "40",
            "retention_years": "3",
        },
    )
    assert response.status_code == 302
    d = Scenario.objects.get(fiscal_year=fy, label="D")
    assert (
        staff_client.post(
            f"/years/2025/options/{d.pk}/",
            {"label": "A", "individual_bp": "50", "cash_bp": "40", "retention_years": "3"},
        ).status_code
        == 200
    )  # label clash
    assert (
        staff_client.post(
            f"/years/2025/options/{d.pk}/",
            {"label": "D", "individual_bp": "55", "cash_bp": "40", "retention_years": "3"},
        ).status_code
        == 302
    )
    assert staff_client.get(f"/years/2025/options/{d.pk}/").status_code == 200
    assert staff_client.post(f"/years/2025/options/{d.pk}/", {"delete": "1"}).status_code == 302
    assert not Scenario.objects.filter(pk=d.pk).exists()

    # The members decide; the allocation is posted.
    a = fy.scenarios.get(label="A")
    assert staff_client.post("/years/2025/adopt/", {"scenario": a.pk}).status_code == 302
    fy.refresh_from_db()
    assert not fy.is_adopted  # missing confirmation
    staff_client.post(
        "/years/2025/adopt/", {"scenario": a.pk, "decided_on": "2026-02-01", "confirm": "on"}
    )
    fy.refresh_from_db()
    assert fy.is_adopted
    page = staff_client.get("/years/2025/").content.decode()
    assert "allocation by member" in page

    # Locked years refuse edits.
    assert staff_client.get("/years/2025/edit/").status_code == 302
    assert staff_client.post("/years/2025/patronage/", formset).status_code == 302
    assert staff_client.post("/years/2025/options/", {"label": "Z"}).status_code == 302
    assert staff_client.get(f"/years/2025/options/{a.pk}/").status_code == 302

    # Reopen, decide again, then pay.
    assert staff_client.post("/years/2025/reopen/", {}).status_code == 302
    assert staff_client.post("/years/2025/reopen/", {"on": "2026-02-02"}).status_code == 302
    fy.refresh_from_db()
    assert not fy.is_adopted
    staff_client.post(
        "/years/2025/adopt/", {"scenario": a.pk, "decided_on": "2026-02-03", "confirm": "on"}
    )
    assert staff_client.post("/years/2025/pay/", {}).status_code == 302
    staff_client.post("/years/2025/pay/", {"on": "2026-10-01"})  # after the deadline: warns
    fy.refresh_from_db()
    assert fy.is_paid
    staff_client.post("/years/2025/pay/", {"on": "2026-10-02"})  # already paid: error message
    assert account_balance(AccountRole.PATRONAGE_PAYABLE) == 0

    # Pay out everything due by 2030.
    page = staff_client.get("/payouts/?through_year=2030").content.decode()
    assert "Due by 2030" in page
    allocation_ids = [str(x.pk) for x in fy.allocations.all()]
    response = staff_client.post(
        "/payouts/", {"through_year": "2030", "paid_on": "2030-06-30", "allocation": allocation_ids}
    )
    assert response.status_code == 302
    assert account_balance(AccountRole.MEMBER_CAPITAL) == 0
    assert (
        staff_client.post("/payouts/", {"through_year": "2030", "paid_on": ""}).status_code == 200
    )
    staff_client.post("/payouts/", {"through_year": "x", "paid_on": "2030-06-30", "allocation": []})


def test_adopt_error_messages(staff_client, fiscal_year):
    low = Scenario.objects.create(
        fiscal_year=fiscal_year, label="D", individual_bp=6000, cash_bp=1000, retention_years=5
    )
    staff_client.post(
        "/years/2025/adopt/", {"scenario": low.pk, "decided_on": "2026-02-01", "confirm": "on"}
    )
    fiscal_year.refresh_from_db()
    assert not fiscal_year.is_adopted
    assert staff_client.post("/years/2025/pay/", {"on": "2026-03-01"}).status_code == 302


def test_comparison_needs_net_margin(staff_client, coop):
    staff_client.post("/years/new/", {"year": "2024"})
    assert staff_client.get("/years/2024/compare/").status_code == 302
    assert staff_client.get("/years/2024/compare.pdf").status_code == 404


def test_single_payout(staff_client, paid_year, members):
    allocation = paid_year.allocations.get(member=members[0])
    response = staff_client.post(
        "/payouts/single/",
        {
            "allocation": allocation.pk,
            "amount_cents": "1,000.00",
            "paid_on": "2027-01-01",
            "note": "Left the co-op",
        },
    )
    assert response.status_code == 302
    assert allocation.redemptions.get().amount_cents == 100_000
    staff_client.post(
        "/payouts/single/",
        {"allocation": allocation.pk, "amount_cents": "999999999", "paid_on": "2027-01-01"},
    )
    assert allocation.redemptions.count() == 1
    assert staff_client.post("/payouts/single/", {"allocation": allocation.pk}).status_code == 302


def test_discard_import(staff_client, fiscal_year):
    upload = io.BytesIO(b"ID,Hours\nE001,5\n")
    upload.name = "x.csv"
    staff_client.post("/years/2025/import/", {"file": upload})
    batch = ImportBatch.objects.get()
    response = staff_client.post(
        f"/years/2025/import/{batch.pk}/",
        {"id_column": "ID", "hours_columns": ["Hours"], "discard": "1"},
    )
    assert response.status_code == 302
    batch.refresh_from_db()
    assert batch.status == "discarded"


def test_import_upload_errors(staff_client, fiscal_year):
    empty = io.BytesIO(b"   ")
    empty.name = "empty.csv"
    response = staff_client.post("/years/2025/import/", {"file": empty})
    assert response.status_code == 200 and b"empty" in response.content


def test_import_review_problem_shown(staff_client, fiscal_year):
    upload = io.BytesIO(b"ID,Hours\nE001,abc\n")
    upload.name = "bad.csv"
    staff_client.post("/years/2025/import/", {"file": upload})
    batch = ImportBatch.objects.get()
    response = staff_client.post(
        f"/years/2025/import/{batch.pk}/",
        {"id_column": "ID", "hours_columns": ["Hours"], "apply": "1"},
    )
    assert response.status_code == 200 and b"Fix the problems" in response.content
    response = staff_client.post(f"/years/2025/import/{batch.pk}/", {"id_column": "ID"})
    assert b"at least one hours column" in response.content


def test_opening_balances_upload_and_confirm(staff_client, members):
    upload = io.BytesIO(b"member,year,held,payout_year\nM-001,2020,1000.00,2025\n")
    upload.name = "opening.csv"
    response = staff_client.post("/opening-balances/", {"file": upload, "as_of": "2021-01-01"})
    assert response.status_code == 200 and b"Save 1 opening balances" in response.content
    response = staff_client.post("/opening-balances/", {"confirm": "1"})
    assert response.status_code == 302
    assert account_balance(AccountRole.MEMBER_CAPITAL) == 100_000
    assert staff_client.get("/years/2020/").status_code == 200
    assert staff_client.post("/opening-balances/", {"confirm": "1"}).status_code == 302


def test_opening_balances_with_errors(staff_client, members):
    upload = io.BytesIO(b"member,year,held\nnobody,2020,5\n")
    upload.name = "opening.csv"
    response = staff_client.post("/opening-balances/", {"file": upload, "as_of": "2021-01-01"})
    assert b"no member matches" in response.content
    response = staff_client.post("/opening-balances/", {"confirm": "1"})
    assert response.status_code == 200


@pytest.mark.parametrize("url", ["/years/1999/", "/members/999/", "/ledger/999/"])
def test_not_found(staff_client, url):
    assert staff_client.get(url).status_code == 404


def test_dashboard_without_data(staff_client):
    page = staff_client.get("/").content.decode()
    assert "No years yet" in page


def test_dashboard_with_draft(staff_client, fiscal_year):
    assert "Continue FY2025" in staff_client.get("/").content.decode()


def test_historical_year_and_statement_of_opening_only_member(staff_client, members):
    from patronbook.patronage import services

    services.record_opening_balances(
        [services.OpeningBalance(members[0], 2020, 10_000, 2025)], as_of=dt.date(2021, 1, 1)
    )
    assert staff_client.get("/years/2020/").status_code == 200
    assert staff_client.get(f"/members/{members[0].pk}/statement/").status_code == 200
    assert staff_client.get(f"/members/{members[0].pk}/statement/2020/").status_code == 404
