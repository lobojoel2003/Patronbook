"""Reading opening capital-account balances from a spreadsheet export.

Most co-ops arrive with years of history in a spreadsheet. Each row says how much of
one year's allocation a member still has in their account and when it is due::

    member,year,held,payout_year,cash,notice
    M-014,2021,1840.22,2026,460.06,qualified
    Dana Reyes,2022,2210.00,2027,,

``member`` is matched against member number, payroll ID, email, then name.
"""

from __future__ import annotations

from dataclasses import dataclass

from patronbook.coop.models import Cooperative, Member, NoticeType
from patronbook.money import ParseError, parse_cents
from patronbook.patronage.payroll import _norm, read_table
from patronbook.patronage.services import OpeningBalance

COLUMN_ALIASES = {
    "member": ["member", "member number", "member id", "name", "member name", "payroll id"],
    "year": ["year", "fiscal year", "fy", "allocation year"],
    "held": ["held", "retained", "balance", "amount held", "still held", "outstanding"],
    "payout_year": ["payout year", "due year", "redemption year", "pay year", "due"],
    "cash": ["cash", "cash paid", "cash portion"],
    "notice": ["notice", "notice type"],
}


@dataclass
class OpeningPreview:
    rows: list[OpeningBalance]
    errors: list[str]

    @property
    def total_cents(self) -> int:
        return sum(r.retained_cents for r in self.rows)


def _column(headers: list[str], key: str) -> str | None:
    normed = {_norm(h): h for h in headers}
    for alias in COLUMN_ALIASES[key]:
        if alias in normed:
            return normed[alias]
    return None


def _find_member(value: str) -> Member | None:
    v = value.strip()
    if not v:
        return None
    for lookup in ("member_number__iexact", "payroll_id__iexact", "email__iexact", "name__iexact"):
        match = Member.objects.filter(**{lookup: v}).first()
        if match:
            return match
    return None


def parse_opening_balances(text: str) -> OpeningPreview:
    table = read_table(text)
    cols = {key: _column(table.headers, key) for key in COLUMN_ALIASES}
    missing = [k for k in ("member", "year", "held") if not cols[k]]
    if missing:
        return OpeningPreview([], [f"The file needs a column for: {', '.join(missing)}."])
    default_notice = Cooperative.load().default_notice_type
    rows, errors, seen = [], [], set()
    for number, row in table.numbered():
        member = _find_member(row[cols["member"]])
        if member is None:
            errors.append(f"Row {number}: no member matches “{row[cols['member']]}”.")
            continue
        try:
            year = int(row[cols["year"]].upper().removeprefix("FY").strip())
            held = parse_cents(row[cols["held"]], allow_blank=False)
            cash = parse_cents(row.get(cols["cash"], "")) if cols["cash"] else 0
            payout_raw = row.get(cols["payout_year"], "").strip() if cols["payout_year"] else ""
            payout = int(payout_raw) if payout_raw else None
        except (ValueError, ParseError) as exc:
            errors.append(f"Row {number}: {exc}")
            continue
        if held <= 0:
            errors.append(f"Row {number}: the amount held must be more than zero.")
            continue
        if payout is not None and payout < year:
            errors.append(f"Row {number}: the payout year is before the allocation year.")
            continue
        notice_raw = row.get(cols["notice"], "").strip().lower() if cols["notice"] else ""
        notice = default_notice
        if notice_raw.startswith("non"):
            notice = NoticeType.NONQUALIFIED
        elif notice_raw.startswith("qual"):
            notice = NoticeType.QUALIFIED
        if (member.pk, year) in seen:
            errors.append(f"Row {number}: {member.name} already has a row for {year}.")
            continue
        seen.add((member.pk, year))
        rows.append(
            OpeningBalance(
                member=member,
                year=year,
                retained_cents=held,
                due_year=payout,
                cash_cents=cash,
                notice_type=notice,
            )
        )
    return OpeningPreview(rows, errors)
