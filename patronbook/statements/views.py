from __future__ import annotations

import io
import zipfile

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.text import slugify

from patronbook.coop.models import Member
from patronbook.coop.permissions import staff_required
from patronbook.patronage.models import FiscalYear
from patronbook.statements.builder import build_statement, statement_years
from patronbook.statements.pdf import statement_pdf


def _pick_year(member: Member, year: int | None) -> FiscalYear | None:
    if year is None:
        years = statement_years(member)
        return years[0] if years else None
    fy = get_object_or_404(FiscalYear, year=year, is_historical=False)
    if not fy.allocations.filter(member=member).exists():
        raise Http404("No allocation for that year.")
    return fy


def _render_statement(request, member: Member, year: int | None, *, staff_view: bool):
    fy = _pick_year(member, year)
    statement = build_statement(member, fy)
    return render(
        request,
        "statements/statement.html",
        {
            "statement": statement,
            "member": member,
            "fy": fy,
            "years": statement_years(member),
            "staff_view": staff_view,
        },
    )


def _pdf_response(member: Member, year: int | None) -> HttpResponse:
    fy = _pick_year(member, year)
    pdf = statement_pdf(build_statement(member, fy))
    label = fy.label if fy else "current"
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = (
        f'inline; filename="statement-{label}-{slugify(member.name)}.pdf"'
    )
    return response


def _own_member(request) -> Member | None:
    return getattr(request.user, "member", None)


@login_required
def my_statement(request, year: int | None = None):
    member = _own_member(request)
    if member is None:
        return render(request, "statements/no_member.html", status=200)
    return _render_statement(request, member, year, staff_view=False)


@login_required
def my_statement_pdf(request, year: int | None = None):
    member = _own_member(request)
    if member is None:
        raise Http404("This login is not linked to a member.")
    return _pdf_response(member, year)


@staff_required
def member_statement(request, pk: int, year: int | None = None):
    member = get_object_or_404(Member, pk=pk)
    return _render_statement(request, member, year, staff_view=True)


@staff_required
def member_statement_pdf(request, pk: int, year: int | None = None):
    return _pdf_response(get_object_or_404(Member, pk=pk), year)


@staff_required
def year_statements_zip(request, year: int):
    fy = get_object_or_404(FiscalYear, year=year, is_historical=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for allocation in fy.allocations.select_related("member").order_by("member__name"):
            member = allocation.member
            pdf = statement_pdf(build_statement(member, fy))
            archive.writestr(f"{fy.label}/{slugify(member.name)}.pdf", pdf)
    response = HttpResponse(buf.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="statements-{fy.label}.zip"'
    return response
