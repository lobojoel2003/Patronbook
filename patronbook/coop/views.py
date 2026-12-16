from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from patronbook.coop.forms import CooperativeForm, InviteForm, LedgerAccountFormSet, MemberForm
from patronbook.coop.models import Cooperative, Member, MemberStatus
from patronbook.coop.permissions import staff_required
from patronbook.ledger.models import AccountRole, JournalEntry, LedgerAccount
from patronbook.ledger.services import account_balance, member_payable_balances
from patronbook.patronage.forms import SinglePayoutForm
from patronbook.patronage.models import FiscalYear
from patronbook.patronage.services import all_capital_accounts, capital_account, payout_schedule
from patronbook.statements.builder import build_statement, statement_years
from patronbook.version import build_info


def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    info = build_info()
    return JsonResponse(
        {"status": "ok", "version": info.version, "build": info.build, "commit": info.commit}
    )


@login_required
def home(request):
    if request.user.is_staff:
        return dashboard(request)
    return redirect("my-statement")


@staff_required
def dashboard(request):
    accounts = all_capital_accounts(Member.objects.all())
    schedule = payout_schedule(accounts)
    this_year = timezone.localdate().year
    current = FiscalYear.objects.filter(is_historical=False).order_by("-year").first()
    due_now = sum(cents for year, cents in schedule if year <= this_year)
    context = {
        "held_cents": sum(a.held_cents for a in accounts),
        "collective_cents": account_balance(AccountRole.COLLECTIVE_RESERVE),
        "payable_cents": account_balance(AccountRole.PATRONAGE_PAYABLE),
        "member_count": Member.objects.filter(status=MemberStatus.ACTIVE).count(),
        "members_with_balance": sum(1 for a in accounts if a.held_cents),
        "schedule": schedule,
        "schedule_max": max((c for _, c in schedule), default=0),
        "this_year": this_year,
        "due_now_cents": due_now,
        "current": current,
        "recent_entries": JournalEntry.objects.prefetch_related("lines")[:6],
        "years": FiscalYear.objects.filter(is_historical=False).order_by("-year")[:6],
    }
    return render(request, "coop/dashboard.html", context)


@staff_required
def member_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    members = Member.objects.select_related("user")
    if query:
        members = members.filter(
            Q(name__icontains=query)
            | Q(preferred_name__icontains=query)
            | Q(email__icontains=query)
            | Q(member_number__icontains=query)
            | Q(payroll_id__icontains=query)
        )
    if status in MemberStatus.values:
        members = members.filter(status=status)
    accounts = {a.member.pk: a for a in all_capital_accounts(members)}
    payable = member_payable_balances()
    rows = [
        {"member": m, "account": accounts.get(m.pk), "payable": payable.get(m.pk, 0)}
        for m in members
    ]
    return render(
        request,
        "coop/member_list.html",
        {
            "rows": rows,
            "query": query,
            "status": status,
            "statuses": MemberStatus.choices,
            "total_held": sum(r["account"].held_cents for r in rows if r["account"]),
        },
    )


@staff_required
def member_create(request):
    form = MemberForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        messages.success(request, f"Added {member.name}.")
        return redirect(member)
    return render(request, "coop/member_form.html", {"form": form, "creating": True})


@staff_required
def member_edit(request, pk: int):
    member = get_object_or_404(Member, pk=pk)
    form = MemberForm(request.POST or None, instance=member)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Saved {member.name}.")
        return redirect(member)
    return render(request, "coop/member_form.html", {"form": form, "member": member})


@staff_required
def member_detail(request, pk: int):
    member = get_object_or_404(Member.objects.select_related("user"), pk=pk)
    statement = build_statement(member, None)
    account = statement.account
    payout_form = SinglePayoutForm(initial={"paid_on": timezone.localdate()})
    return render(
        request,
        "coop/member_detail.html",
        {
            "member": member,
            "statement": statement,
            "account": account,
            "years": statement_years(member),
            "records": member.patronage_records.select_related("fiscal_year").order_by(
                "-fiscal_year__year"
            ),
            "payout_form": payout_form,
            "payable_cents": member_payable_balances().get(member.pk, 0),
        },
    )


@staff_required
@require_POST
def member_invite(request, pk: int):
    member = get_object_or_404(Member, pk=pk)
    if not member.email:
        messages.error(request, f"Add an email address for {member.name} first.")
        return redirect(member)
    User = get_user_model()
    with transaction.atomic():
        if member.user is None:
            username = member.email.lower()
            if User.objects.filter(username=username).exists():
                messages.error(request, f"A login for {member.email} already exists.")
                return redirect(member)
            user = User.objects.create_user(username=username, email=member.email)
            user.set_unusable_password()
            user.first_name = member.display_name[:150]
            user.save()
            member.user = user
            member.save(update_fields=["user"])
    reset = InviteForm({"email": member.email}, invitee=member.user)
    if reset.is_valid():
        reset.save(
            request=request,
            use_https=request.is_secure(),
            subject_template_name="registration/invite_subject.txt",
            email_template_name="registration/invite_email.txt",
            extra_email_context={"coop": Cooperative.load(), "member": member},
        )
    messages.success(
        request, f"Sent {member.display_name} an email to set a password and see their statement."
    )
    return redirect(member)


@staff_required
def member_capital_json(request, pk: int):
    member = get_object_or_404(Member, pk=pk)
    account = capital_account(member)
    return JsonResponse(
        {
            "member": member.name,
            "held_cents": account.held_cents,
            "schedule": [{"year": y, "cents": c} for y, c in account.schedule()],
        }
    )


@staff_required
def settings_view(request):
    coop = Cooperative.load()
    form = CooperativeForm(request.POST or None, instance=coop, prefix="coop")
    formset = LedgerAccountFormSet(
        request.POST or None, queryset=LedgerAccount.objects.all(), prefix="acct"
    )
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        form.save()
        formset.save()
        messages.success(request, "Settings saved.")
        return redirect("settings")
    return render(request, "coop/settings.html", {"form": form, "formset": formset})
