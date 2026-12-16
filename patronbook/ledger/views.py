from __future__ import annotations

import csv
import datetime as dt
import io

from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from patronbook.coop.models import Member
from patronbook.coop.permissions import staff_required
from patronbook.ledger.exports import quickbooks_csv, xero_csv
from patronbook.ledger.models import EntryKind, JournalEntry
from patronbook.ledger.services import ledger_is_balanced, member_payable_balances, trial_balance
from patronbook.money import cents_to_decimal_str
from patronbook.patronage.models import FiscalYear, Redemption
from patronbook.patronage.services import all_capital_accounts
from patronbook.patronage.tax import form_1099_patr_csv, form_1099_patr_rows


@staff_required
def journal(request):
    entries = JournalEntry.objects.prefetch_related("lines__account", "lines__member")
    kind = request.GET.get("kind", "")
    year = request.GET.get("year", "")
    if kind in EntryKind.values:
        entries = entries.filter(kind=kind)
    if year.isdigit():
        entries = entries.filter(fiscal_year=int(year))
    page = Paginator(entries, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "ledger/journal.html",
        {
            "page": page,
            "kinds": EntryKind.choices,
            "kind": kind,
            "year": year,
            "years": FiscalYear.objects.values_list("year", flat=True),
            "balanced": ledger_is_balanced(),
        },
    )


@staff_required
def entry_detail(request, pk: int):
    entry = get_object_or_404(
        JournalEntry.objects.prefetch_related("lines__account", "lines__member"), pk=pk
    )
    lines = list(entry.lines.all())
    return render(
        request,
        "ledger/entry_detail.html",
        {
            "entry": entry,
            "lines": lines,
            "debits": sum(line.debit_cents for line in lines),
            "credits": sum(line.credit_cents for line in lines),
        },
    )


@staff_required
def trial_balance_view(request):
    as_of = None
    raw = request.GET.get("as_of")
    if raw:
        try:
            as_of = dt.date.fromisoformat(raw)
        except ValueError:
            as_of = None
    rows = trial_balance(as_of)
    return render(
        request,
        "ledger/trial_balance.html",
        {
            "rows": rows,
            "as_of": as_of,
            "debits": sum(r.debit_cents for r in rows),
            "credits": sum(r.credit_cents for r in rows),
        },
    )


def _entries_for(request):
    entries = JournalEntry.objects.all()
    year = request.GET.get("year", "")
    start = request.GET.get("from", "")
    end = request.GET.get("to", "")
    label = "all"
    if year.isdigit():
        entries = entries.filter(fiscal_year=int(year))
        label = f"FY{year}"
    try:
        if start:
            entries = entries.filter(date__gte=dt.date.fromisoformat(start))
            label = f"{label}-from-{start}"
        if end:
            entries = entries.filter(date__lte=dt.date.fromisoformat(end))
            label = f"{label}-to-{end}"
    except ValueError:
        pass
    return entries, label


def _csv_response(text: str, filename: str) -> HttpResponse:
    response = HttpResponse(text, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@staff_required
def exports(request):
    years = FiscalYear.objects.filter(is_historical=False).order_by("-year")
    paid_years = sorted(
        {fy.cash_paid_on.year for fy in years if fy.cash_paid_on}
        | set(Redemption.objects.values_list("paid_on__year", flat=True)),
        reverse=True,
    )
    tax_year = request.GET.get("tax_year")
    tax_year = (
        int(tax_year)
        if tax_year and tax_year.isdigit()
        else (paid_years[0] if paid_years else timezone.localdate().year)
    )
    return render(
        request,
        "ledger/exports.html",
        {
            "years": years,
            "tax_years": paid_years,
            "tax_year": tax_year,
            "form_rows": form_1099_patr_rows(tax_year),
        },
    )


@staff_required
def export_quickbooks(request):
    entries, label = _entries_for(request)
    summarize = request.GET.get("summarize") == "1"
    return _csv_response(
        quickbooks_csv(entries, summarize=summarize), f"patronbook-quickbooks-{label}.csv"
    )


@staff_required
def export_xero(request):
    entries, label = _entries_for(request)
    summarize = request.GET.get("summarize") == "1"
    return _csv_response(xero_csv(entries, summarize=summarize), f"patronbook-xero-{label}.csv")


@staff_required
def export_1099_patr(request, tax_year: int):
    return _csv_response(form_1099_patr_csv(tax_year), f"1099-PATR-{tax_year}.csv")


@staff_required
def export_balances(request):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(
        [
            "Member",
            "Member number",
            "Status",
            "Held in capital account",
            "Cash portion owed",
            "Next payout year",
            "Next payout amount",
        ]
    )
    payable = member_payable_balances()
    for account in all_capital_accounts(Member.objects.all()):
        nxt = account.next_payout
        writer.writerow(
            [
                account.member.name,
                account.member.member_number or "",
                account.member.get_status_display(),
                cents_to_decimal_str(account.held_cents),
                cents_to_decimal_str(payable.get(account.member.pk, 0)),
                nxt.due_year if nxt else "",
                cents_to_decimal_str(nxt.outstanding_cents) if nxt else "",
            ]
        )
    return _csv_response(out.getvalue(), f"capital-accounts-{timezone.localdate():%Y-%m-%d}.csv")
