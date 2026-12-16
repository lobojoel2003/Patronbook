from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from patronbook.coop.fields import MoneyField
from patronbook.coop.models import Cooperative, Member
from patronbook.coop.permissions import staff_required
from patronbook.money import cents_to_decimal_str
from patronbook.patronage import services
from patronbook.patronage.engine import AllocationError
from patronbook.patronage.forms import (
    AdoptForm,
    DateActionForm,
    FiscalYearForm,
    MappingForm,
    NewFiscalYearForm,
    OpeningBalancesForm,
    PatronageRecordForm,
    PayoutRunForm,
    ScenarioForm,
    SinglePayoutForm,
    UploadForm,
)
from patronbook.patronage.models import (
    FiscalYear,
    ImportBatch,
    ImportStatus,
    MemberAllocation,
    PatronageRecord,
    RecordSource,
    Scenario,
)
from patronbook.patronage.opening import parse_opening_balances
from patronbook.patronage.payroll import (
    ImportProblem,
    Mapping,
    apply_import,
    build_preview,
    decode,
    read_table,
    start_import,
)
from patronbook.statements.pdf import comparison_pdf


def _year(year: int) -> FiscalYear:
    return get_object_or_404(FiscalYear, year=year)


# ----------------------------------------------------------------------- years


@staff_required
def year_list(request):
    years = FiscalYear.objects.select_related("adopted_scenario").prefetch_related("allocations")
    rows = []
    for fy in years:
        allocations = list(fy.allocations.all())
        rows.append(
            {
                "fy": fy,
                "allocated": sum(a.allocated_cents for a in allocations),
                "cash": sum(a.cash_cents for a in allocations),
                "retained": sum(a.retained_cents for a in allocations),
                "members": len(allocations),
            }
        )
    form = NewFiscalYearForm(initial={"year": timezone.localdate().year})
    return render(request, "patronage/year_list.html", {"rows": rows, "form": form})


@staff_required
def year_create(request):
    form = NewFiscalYearForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        fy = services.create_fiscal_year(
            form.cleaned_data["year"], net_margin_cents=form.cleaned_data["net_margin_cents"]
        )
        messages.success(request, f"Opened {fy.label} with three options to compare.")
        return redirect(fy)
    return render(request, "patronage/year_create.html", {"form": form})


@staff_required
def year_detail(request, year: int):
    fy = _year(year)
    if fy.is_historical:
        allocations = fy.allocations.select_related("member")
        return render(
            request, "patronage/year_historical.html", {"fy": fy, "allocations": allocations}
        )
    results = services.compare_scenarios(fy) if not fy.is_adopted else []
    allocations = list(fy.allocations.select_related("member").order_by("member__name"))
    totals = fy.totals()
    context = {
        "fy": fy,
        "totals": totals,
        "results": results,
        "allocations": allocations,
        "alloc_totals": {
            "allocated": sum(a.allocated_cents for a in allocations),
            "cash": sum(a.cash_cents for a in allocations),
            "retained": sum(a.retained_cents for a in allocations),
            "hours": sum((a.hours for a in allocations), Decimal("0")),
            "collective": (fy.net_margin_cents or 0) - sum(a.allocated_cents for a in allocations),
        },
        "adopt_form": AdoptForm(fiscal_year=fy) if not fy.is_adopted else None,
        "pay_form": DateActionForm(label="Date the cash was paid")
        if fy.is_adopted and not fy.is_paid
        else None,
        "reopen_form": DateActionForm(label="Date of reversal")
        if fy.is_adopted and not fy.is_paid
        else None,
        "today": timezone.localdate(),
        "pending_imports": fy.import_batches.filter(status=ImportStatus.PENDING),
    }
    return render(request, "patronage/year_detail.html", context)


@staff_required
def year_edit(request, year: int):
    fy = _year(year)
    if fy.is_locked:
        messages.error(request, f"{fy.label} has been decided. Reopen it to change these details.")
        return redirect(fy)
    form = FiscalYearForm(request.POST or None, instance=fy)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Saved {fy.label}.")
        return redirect(fy)
    return render(request, "patronage/year_edit.html", {"fy": fy, "form": form})


# ----------------------------------------------------------------------- patronage


class RecordEditForm(forms.ModelForm):
    wages_cents = MoneyField(label="Gross wages", required=False, allow_negative=False)

    class Meta:
        model = PatronageRecord
        fields = ["hours", "wages_cents", "included"]

    def clean_wages_cents(self):
        return self.cleaned_data["wages_cents"] or 0

    def clean_hours(self):
        hours = self.cleaned_data["hours"]
        if hours is not None and hours < 0:
            raise forms.ValidationError("Hours cannot be negative.")
        return hours


RecordFormSet = forms.modelformset_factory(
    PatronageRecord, form=RecordEditForm, extra=0, can_delete=True
)


@staff_required
def patronage_edit(request, year: int):
    fy = _year(year)
    records = fy.patronage_records.select_related("member", "import_batch")
    locked = fy.is_locked
    formset = RecordFormSet(
        request.POST if request.method == "POST" and "save" in request.POST else None,
        queryset=records,
        prefix="rec",
    )
    add_form = PatronageRecordForm(
        request.POST if request.method == "POST" and "add" in request.POST else None,
        fiscal_year=fy,
        prefix="add",
    )
    if request.method == "POST" and not locked:
        if "save" in request.POST and formset.is_valid():
            formset.save()
            messages.success(request, "Patronage saved.")
            return redirect("patronage-edit", year=fy.year)
        if "add" in request.POST and add_form.is_valid():
            record = add_form.save(commit=False)
            record.fiscal_year = fy
            record.source = RecordSource.MANUAL
            record.save()
            messages.success(request, f"Added {record.member.name}.")
            return redirect("patronage-edit", year=fy.year)
    elif request.method == "POST" and locked:
        messages.error(request, f"{fy.label} has been decided. Reopen it to change patronage.")
        return redirect(fy)
    return render(
        request,
        "patronage/patronage_edit.html",
        {
            "fy": fy,
            "formset": formset,
            "add_form": add_form,
            "totals": fy.totals(),
            "locked": locked,
            "batches": fy.import_batches.all()[:10],
        },
    )


@staff_required
def import_upload(request, year: int):
    fy = _year(year)
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            batch = start_import(fy, upload.name, upload.read(), user=request.user)
        except ImportProblem as exc:
            form.add_error("file", str(exc))
        else:
            return redirect("import-review", year=fy.year, pk=batch.pk)
    return render(request, "patronage/import_upload.html", {"fy": fy, "form": form})


@staff_required
def import_review(request, year: int, pk: int):
    fy = _year(year)
    batch = get_object_or_404(ImportBatch, pk=pk, fiscal_year=fy)
    table = read_table(batch.content)
    if request.method == "POST":
        form = MappingForm(request.POST, headers=table.headers)
    else:
        initial = {**batch.mapping, "replace": True}
        form = MappingForm(initial=initial, headers=table.headers)
    preview = problem = None
    mapping = Mapping.from_dict(form.data if form.is_bound else batch.mapping)
    if form.is_bound and form.is_valid():
        data = form.cleaned_data
        mapping = Mapping(
            id_column=data["id_column"],
            name_column=data["name_column"],
            first_name_column=data["first_name_column"],
            last_name_column=data["last_name_column"],
            email_column=data["email_column"],
            hours_columns=data["hours_columns"],
            wages_column=data["wages_column"],
        )
        if "apply" in request.POST and batch.status == ImportStatus.PENDING:
            try:
                result = apply_import(
                    batch, mapping, create_missing=data["create_missing"], replace=data["replace"]
                )
            except ImportProblem as exc:
                problem = str(exc)
            else:
                messages.success(
                    request,
                    f"Imported {len(result.matched)} people and "
                    f"{result.total_hours:,.2f} hours from {batch.filename}.",
                )
                return redirect("patronage-edit", year=fy.year)
        elif "discard" in request.POST and batch.status == ImportStatus.PENDING:
            batch.status = ImportStatus.DISCARDED
            batch.save(update_fields=["status"])
            messages.info(request, f"Discarded {batch.filename}.")
            return redirect("patronage-edit", year=fy.year)
        else:
            batch.mapping = mapping.as_dict()
            batch.save(update_fields=["mapping"])
    if problem is None:
        try:
            preview = build_preview(table, mapping)
        except ImportProblem as exc:
            problem = str(exc)
    return render(
        request,
        "patronage/import_review.html",
        {
            "fy": fy,
            "batch": batch,
            "form": form,
            "preview": preview,
            "problem": problem,
            "sample": table.rows[:5],
            "headers": table.headers,
        },
    )


# ----------------------------------------------------------------------- options


@staff_required
def scenario_list(request, year: int):
    fy = _year(year)
    form = ScenarioForm(
        request.POST or None,
        fiscal_year=fy,
        initial={
            "label": services.next_scenario_label(fy) if fy.scenarios.count() < 26 else "",
            "individual_bp": Cooperative.load().default_individual_bp,
            "cash_bp": Cooperative.load().default_cash_bp,
            "retention_years": Cooperative.load().default_retention_years,
        },
    )
    if request.method == "POST":
        if fy.is_locked:
            messages.error(request, f"{fy.label} has been decided; its options are fixed.")
            return redirect(fy)
        if form.is_valid():
            scenario = form.save(commit=False)
            scenario.fiscal_year = fy
            scenario.position = fy.scenarios.count()
            scenario.save()
            messages.success(request, f"Added option {scenario.label}.")
            return redirect("scenario-list", year=fy.year)
    return render(
        request,
        "patronage/scenario_list.html",
        {"fy": fy, "form": form, "results": services.compare_scenarios(fy)},
    )


@staff_required
def scenario_edit(request, year: int, pk: int):
    fy = _year(year)
    scenario = get_object_or_404(Scenario, pk=pk, fiscal_year=fy)
    if fy.is_locked:
        messages.error(request, f"{fy.label} has been decided; its options are fixed.")
        return redirect(fy)
    form = ScenarioForm(request.POST or None, instance=scenario, fiscal_year=fy)
    if request.method == "POST":
        if "delete" in request.POST:
            scenario.delete()
            messages.info(request, f"Removed option {scenario.label}.")
            return redirect("scenario-list", year=fy.year)
        if form.is_valid():
            form.save()
            messages.success(request, f"Saved option {scenario.label}.")
            return redirect("scenario-list", year=fy.year)
    return render(
        request, "patronage/scenario_edit.html", {"fy": fy, "form": form, "scenario": scenario}
    )


def comparison_context(fy: FiscalYear) -> dict:
    results = services.compare_scenarios(fy)
    ok = [r for r in results if r.allocation]
    totals = fy.totals()
    member_ids = sorted({m.member_id for r in ok for m in r.allocation.members})
    members = Member.objects.in_bulk(member_ids)
    records = {r.member_id: r for r in fy.included_records()}
    rows = []
    for member_id in sorted(member_ids, key=lambda i: members[i].name):
        rows.append(
            {
                "member": members[member_id],
                "hours": records[member_id].hours if member_id in records else Decimal("0"),
                "shares": [r.allocation.for_member(member_id) for r in ok],
            }
        )
    per_thousand = []
    if fy.basis == "hours" and totals["hours"]:
        for r in ok:
            pool = r.allocation.individual_pool_cents
            amount = int(Decimal(pool) * Decimal(1000) / Decimal(totals["hours"]))
            cash = -(-amount * r.scenario.cash_bp // 10_000) if amount > 0 else 0
            per_thousand.append({"allocated": amount, "cash": cash, "held": amount - cash})
    largest = max((abs(r.allocation.net_margin_cents) for r in ok), default=0)
    return {
        "fy": fy,
        "results": results,
        "ok_results": ok,
        "rows": rows,
        "totals": totals,
        "per_thousand": per_thousand,
        "largest": largest,
        "generated_on": timezone.localdate(),
    }


@staff_required
def comparison_sheet(request, year: int):
    fy = _year(year)
    if fy.net_margin_cents is None:
        messages.error(request, "Enter the year's net margin before comparing options.")
        return redirect(fy)
    return render(request, "patronage/comparison_sheet.html", comparison_context(fy))


@staff_required
def comparison_sheet_pdf(request, year: int):
    fy = _year(year)
    if fy.net_margin_cents is None:
        raise Http404("No net margin yet.")
    pdf = comparison_pdf(comparison_context(fy))
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="patronage-options-FY{fy.year}.pdf"'
    return response


# ----------------------------------------------------------------------- decisions


@staff_required
@require_POST
def year_adopt(request, year: int):
    fy = _year(year)
    form = AdoptForm(request.POST, fiscal_year=fy)
    if not form.is_valid():
        messages.error(request, "Choose an option, the decision date, and tick the confirmation.")
        return redirect(fy)
    try:
        services.adopt_scenario(
            fy,
            form.cleaned_data["scenario"],
            decided_on=form.cleaned_data["decided_on"],
            user=request.user,
        )
    except (services.WorkflowError, AllocationError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"{fy.label} allocation posted. Next: pay the cash portion by "
            f"{fy.payment_deadline:%B %-d, %Y}.",
        )
    return redirect(fy)


@staff_required
@require_POST
def year_reopen(request, year: int):
    fy = _year(year)
    form = DateActionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter the date for the reversing entry.")
        return redirect(fy)
    try:
        services.reopen_fiscal_year(fy, on=form.cleaned_data["on"], user=request.user)
    except services.WorkflowError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{fy.label} reopened. The allocation entry was reversed.")
    return redirect(fy)


@staff_required
@require_POST
def year_pay(request, year: int):
    fy = _year(year)
    form = DateActionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter the date the cash portion was paid.")
        return redirect(fy)
    try:
        fy = services.record_cash_payment(fy, paid_on=form.cleaned_data["on"], user=request.user)
    except services.WorkflowError as exc:
        messages.error(request, str(exc))
    else:
        if fy.cash_paid_on > fy.payment_deadline:
            messages.warning(
                request,
                f"Recorded, but after the {fy.payment_deadline:%B %-d, %Y} deadline. "
                "Ask your tax advisor how this affects the deduction.",
            )
        else:
            messages.success(request, f"Recorded the {fy.label} cash portion as paid.")
    return redirect(fy)


@staff_required
def allocations_csv(request, year: int):
    fy = _year(year)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(
        [
            "Member",
            "Member number",
            "Hours",
            "Gross wages",
            "Share of patronage (%)",
            "Allocated",
            "Paid in cash",
            "Held in capital account",
            "Planned payout year",
            "Notice",
        ]
    )
    for a in fy.allocations.select_related("member").order_by("member__name"):
        writer.writerow(
            [
                a.member.name,
                a.member.member_number or "",
                f"{a.hours:.2f}",
                cents_to_decimal_str(a.wages_cents),
                f"{a.share_percent:.2f}",
                cents_to_decimal_str(a.allocated_cents),
                cents_to_decimal_str(a.cash_cents),
                cents_to_decimal_str(a.retained_cents),
                a.due_year or "",
                a.get_notice_type_display(),
            ]
        )
    response = HttpResponse(out.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="allocations-FY{fy.year}.csv"'
    return response


# ----------------------------------------------------------------------- payouts


@staff_required
def payouts(request):
    this_year = timezone.localdate().year
    form = PayoutRunForm(
        request.POST or request.GET or None,
        initial={"through_year": this_year, "paid_on": timezone.localdate()},
    )
    through = this_year
    if form.is_bound and "through_year" in form.data:
        try:
            through = int(form.data["through_year"])
        except (TypeError, ValueError):
            through = this_year
    due = services.payouts_due(through)
    if request.method == "POST":
        if form.is_valid():
            chosen = set(request.POST.getlist("allocation"))
            items = [
                (d.tranche.allocation, d.tranche.outstanding_cents)
                for d in due
                if str(d.tranche.allocation.pk) in chosen
            ]
            try:
                created = services.record_redemptions(
                    items,
                    paid_on=form.cleaned_data["paid_on"],
                    note=form.cleaned_data["note"],
                    user=request.user,
                )
            except services.WorkflowError as exc:
                messages.error(request, str(exc))
            else:
                total = sum(r.amount_cents for r in created)
                messages.success(
                    request, f"Recorded {len(created)} payouts totalling ${total / 100:,.2f}."
                )
                return redirect("payouts")
        else:
            messages.error(request, "Check the payment date.")
    schedule = services.payout_schedule()
    return render(
        request,
        "patronage/payouts.html",
        {
            "form": form,
            "due": due,
            "through": through,
            "due_total": sum(d.tranche.outstanding_cents for d in due),
            "schedule": schedule,
            "schedule_max": max((c for _, c in schedule), default=0),
            "this_year": this_year,
        },
    )


@staff_required
@require_POST
def payout_single(request):
    form = SinglePayoutForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter an amount and a payment date.")
        return redirect(request.POST.get("next") or "payouts")
    allocation = get_object_or_404(
        MemberAllocation.objects.select_related("member", "fiscal_year"),
        pk=form.cleaned_data["allocation"],
    )
    try:
        services.record_redemptions(
            [(allocation, form.cleaned_data["amount_cents"])],
            paid_on=form.cleaned_data["paid_on"],
            note=form.cleaned_data["note"],
            user=request.user,
        )
    except services.WorkflowError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Recorded a payout to {allocation.member.name}.")
    return redirect(allocation.member)


# ----------------------------------------------------------------- opening balances


@staff_required
def opening_balances(request):
    form = OpeningBalancesForm(
        request.POST or None,
        request.FILES or None,
        initial={"as_of": timezone.localdate()},
    )
    preview = None
    if request.method == "POST" and "confirm" in request.POST:
        text = request.session.get("opening_balances_csv")
        as_of = request.session.get("opening_balances_as_of")
        if not text or not as_of:
            messages.error(request, "Upload the file again.")
            return redirect("opening-balances")
        preview = parse_opening_balances(text)
        if preview.errors:
            messages.error(request, "The file has problems; fix them and upload it again.")
        else:
            try:
                with transaction.atomic():
                    services.record_opening_balances(
                        preview.rows,
                        as_of=dt.date.fromisoformat(as_of),
                        user=request.user,
                    )
            except services.WorkflowError as exc:
                messages.error(request, str(exc))
            else:
                del request.session["opening_balances_csv"]
                messages.success(
                    request,
                    f"Brought over {len(preview.rows)} balances totalling "
                    f"${preview.total_cents / 100:,.2f}.",
                )
                return redirect("member-list")
    elif request.method == "POST" and form.is_valid():
        try:
            text = decode(form.cleaned_data["file"].read())
            preview = parse_opening_balances(text)
        except ImportProblem as exc:
            form.add_error("file", str(exc))
        else:
            request.session["opening_balances_csv"] = text
            request.session["opening_balances_as_of"] = form.cleaned_data["as_of"].isoformat()
    return render(request, "patronage/opening_balances.html", {"form": form, "preview": preview})
