"""Data for Form 1099-PATR, Taxable Distributions Received From Cooperatives.

Patronbook prepares the numbers; your filing software or tax preparer files the form.

* **Box 1, patronage dividends**: for allocations whose cash portion was paid (and
  written notice issued) during the tax year, the cash paid plus the stated dollar amount
  of *qualified* written notices of allocation.
* **Box 5, redemption of nonqualified notices**: payouts made during the tax year from
  allocations that were issued with *nonqualified* notices.

Payouts of retained amounts from qualified notices are not reported again: members were
taxed on them in the year they were allocated.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass

from patronbook.coop.models import Cooperative, Member, NoticeType
from patronbook.money import cents_to_decimal_str
from patronbook.patronage.models import MemberAllocation, Redemption

REPORTING_THRESHOLD_CENTS = 1_000  # $10


@dataclass
class Form1099Row:
    member: Member
    box1_cents: int = 0
    box5_cents: int = 0
    federal_withheld_cents: int = 0

    @property
    def meets_threshold(self) -> bool:
        return self.box1_cents >= REPORTING_THRESHOLD_CENTS or self.box5_cents > 0

    @property
    def missing(self) -> list[str]:
        gaps = []
        if not self.member.tin_digits:
            gaps.append("TIN")
        if not (self.member.street and self.member.city and self.member.postal_code):
            gaps.append("address")
        return gaps


def form_1099_patr_rows(tax_year: int) -> list[Form1099Row]:
    rows: dict[int, Form1099Row] = {}

    allocations = MemberAllocation.objects.select_related("member", "fiscal_year").filter(
        fiscal_year__cash_paid_on__year=tax_year, is_opening=False, allocated_cents__gt=0
    )
    for a in allocations:
        row = rows.setdefault(a.member_id, Form1099Row(member=a.member))
        row.box1_cents += a.cash_cents
        if a.notice_type == NoticeType.QUALIFIED:
            row.box1_cents += a.retained_cents

    nonqualified: dict[int, int] = defaultdict(int)
    redemptions = Redemption.objects.select_related("allocation__member").filter(
        paid_on__year=tax_year, allocation__notice_type=NoticeType.NONQUALIFIED
    )
    for r in redemptions:
        nonqualified[r.allocation.member_id] += r.amount_cents
        rows.setdefault(r.allocation.member_id, Form1099Row(member=r.allocation.member))
    for member_id, cents in nonqualified.items():
        rows[member_id].box5_cents += cents

    return sorted(rows.values(), key=lambda r: r.member.name)


HEADERS = [
    "Tax year",
    "Payer name",
    "Payer TIN",
    "Payer street",
    "Payer city",
    "Payer state",
    "Payer ZIP",
    "Payer phone",
    "Recipient name",
    "Recipient TIN",
    "Recipient street",
    "Recipient city",
    "Recipient state",
    "Recipient ZIP",
    "Account number",
    "Box 1 Patronage dividends",
    "Box 4 Federal income tax withheld",
    "Box 5 Redemption of nonqualified notices",
    "File required ($10 or more)",
    "Missing information",
]


def form_1099_patr_csv(tax_year: int) -> str:
    coop = Cooperative.load()
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(HEADERS)
    for row in form_1099_patr_rows(tax_year):
        m = row.member
        writer.writerow(
            [
                tax_year,
                coop.payer_name,
                coop.ein,
                coop.street,
                coop.city,
                coop.state,
                coop.postal_code,
                coop.phone,
                m.name,
                m.tin,
                m.street,
                m.city,
                m.state,
                m.postal_code,
                m.member_number or m.payroll_id or f"M{m.pk}",
                cents_to_decimal_str(row.box1_cents),
                cents_to_decimal_str(row.federal_withheld_cents),
                cents_to_decimal_str(row.box5_cents),
                "Yes" if row.meets_threshold else "No",
                ", ".join(row.missing),
            ]
        )
    return out.getvalue()
