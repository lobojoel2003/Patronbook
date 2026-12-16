"""Reading hours and wages out of a payroll export.

Payroll systems all export CSV a little differently, so the importer:

* accepts UTF-8 (with or without a byte-order mark) and Windows-1252 files;
* sniffs comma, semicolon, tab or pipe delimiters;
* guesses which columns hold the employee ID, name, email, hours and gross wages, and
  lets the bookkeeper correct the guess before anything is saved;
* sums several hour columns (regular + overtime, say) and many rows per person (one per
  pay period) into one total per member for the year; and
* reads ``38.5``, ``1,040.25``, ``38:30`` (hours:minutes) and ``$1,234.56``.
"""

from __future__ import annotations

import csv
import io
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from patronbook.coop.models import Member, MemberStatus
from patronbook.money import ParseError, parse_cents, parse_hours
from patronbook.patronage.models import (
    FiscalYear,
    ImportBatch,
    ImportStatus,
    PatronageRecord,
    RecordSource,
)

MAX_ROWS = 50_000


class ImportProblem(Exception):
    """The file cannot be imported as it stands."""


def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", header.lower()).strip()


ID_HINTS = [
    "employee id",
    "employee number",
    "employee no",
    "emp id",
    "emp no",
    "employee",
    "worker id",
    "payroll id",
    "file number",
    "member number",
    "member id",
    "id",
]
NAME_HINTS = ["employee name", "full name", "name", "worker", "member"]
FIRST_HINTS = ["first name", "first", "given name"]
LAST_HINTS = ["last name", "last", "surname", "family name"]
EMAIL_HINTS = ["email", "email address", "e mail", "work email"]
HOURS_HINTS = [
    "hours",
    "total hours",
    "hours worked",
    "regular hours",
    "reg hours",
    "overtime hours",
    "ot hours",
    "hrs",
    "worked hours",
]
HOURS_EXCLUDE = ["pto", "vacation", "sick", "holiday", "rate", "unpaid", "leave"]
WAGES_HINTS = [
    "gross pay",
    "gross wages",
    "gross",
    "total gross",
    "gross earnings",
    "wages",
    "total pay",
    "earnings",
]


def _find(headers: list[str], hints: list[str], *, exclude: list[str] = ()) -> str | None:
    normed = {h: _norm(h) for h in headers}
    for hint in hints:
        for header, n in normed.items():
            if n == hint and not any(x in n for x in exclude):
                return header
    for hint in hints:
        for header, n in normed.items():
            if hint in n and not any(x in n for x in exclude):
                return header
    return None


@dataclass
class Mapping:
    id_column: str = ""
    name_column: str = ""
    first_name_column: str = ""
    last_name_column: str = ""
    email_column: str = ""
    hours_columns: list[str] = field(default_factory=list)
    wages_column: str = ""

    def as_dict(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, data: dict) -> Mapping:
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def guess_mapping(headers: list[str]) -> Mapping:
    hours_columns = []
    normed = {h: _norm(h) for h in headers}
    for header, n in normed.items():
        is_hours = any(hint == n or hint in n for hint in HOURS_HINTS) or n.endswith(" hrs")
        if is_hours and not any(x in n for x in HOURS_EXCLUDE):
            hours_columns.append(header)
    # Prefer an explicit total over summing its parts.
    totals = [h for h in hours_columns if "total" in _norm(h)]
    if totals:
        hours_columns = totals[:1]
    name = _find(headers, NAME_HINTS, exclude=["first", "last", "id", "number", "no"])
    first = _find(headers, FIRST_HINTS)
    last = _find(headers, LAST_HINTS)
    id_col = _find(headers, ID_HINTS, exclude=["name", "email"])
    return Mapping(
        id_column=id_col or "",
        name_column=name or "",
        first_name_column="" if name else (first or ""),
        last_name_column="" if name else (last or ""),
        email_column=_find(headers, EMAIL_HINTS) or "",
        hours_columns=hours_columns,
        wages_column=_find(headers, WAGES_HINTS, exclude=["rate", "ytd"]) or "",
    )


def decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportProblem("The file is not a text CSV file.")  # pragma: no cover


@dataclass
class Table:
    headers: list[str]
    rows: list[dict[str, str]]
    line_numbers: list[int] = field(default_factory=list)

    def numbered(self):
        """(row number as a spreadsheet shows it, row) pairs; blank rows are skipped."""
        numbers = self.line_numbers or range(2, len(self.rows) + 2)
        return zip(numbers, self.rows, strict=True)


def read_table(text: str) -> Table:
    text = text.lstrip("﻿")
    if not text.strip():
        raise ImportProblem("The file is empty.")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    numbered = [
        (number, row)
        for number, row in enumerate(reader, start=1)
        if any(cell.strip() for cell in row)
    ]
    if not numbered:
        raise ImportProblem("The file is empty.")
    rows = [row for _, row in numbered]
    headers = [h.strip() for h in rows[0]]
    if len(set(headers)) != len(headers):
        seen: dict[str, int] = {}
        unique = []
        for h in headers:
            seen[h] = seen.get(h, 0) + 1
            unique.append(h if seen[h] == 1 else f"{h} ({seen[h]})")
        headers = unique
    if len(rows) - 1 > MAX_ROWS:
        raise ImportProblem(f"The file has more than {MAX_ROWS:,} rows.")
    body = []
    for row in rows[1:]:
        padded = [*row, *[""] * (len(headers) - len(row))]
        body.append({h: padded[i].strip() for i, h in enumerate(headers)})
    return Table(headers=headers, rows=body, line_numbers=[n for n, _ in numbered[1:]])


@dataclass
class ImportLine:
    key: str
    name: str
    email: str
    hours: Decimal = Decimal("0.00")
    wages_cents: int = 0
    row_numbers: list[int] = field(default_factory=list)
    member: Member | None = None
    match: str = ""  # "payroll id", "member number", "email", "name", or ""

    @property
    def is_candidate(self) -> bool:
        return bool(self.member and self.member.status == MemberStatus.CANDIDATE)


@dataclass
class Preview:
    lines: list[ImportLine]
    errors: list[str]
    row_count: int

    @property
    def matched(self) -> list[ImportLine]:
        return [line for line in self.lines if line.member]

    @property
    def unmatched(self) -> list[ImportLine]:
        return [line for line in self.lines if not line.member]

    @property
    def total_hours(self) -> Decimal:
        return sum((line.hours for line in self.lines), Decimal("0.00"))

    @property
    def total_wages_cents(self) -> int:
        return sum(line.wages_cents for line in self.lines)


def _member_index() -> dict[str, dict[str, Member]]:
    index: dict[str, dict[str, Member]] = {"payroll": {}, "number": {}, "email": {}, "name": {}}
    for member in Member.objects.all():
        if member.payroll_id:
            index["payroll"][member.payroll_id.strip().lower()] = member
        if member.member_number:
            index["number"][member.member_number.strip().lower()] = member
        if member.email:
            index["email"][member.email.strip().lower()] = member
        index["name"].setdefault(_norm(member.name), member)
        if member.preferred_name:
            index["name"].setdefault(_norm(member.preferred_name), member)
    return index


def build_preview(table: Table, mapping: Mapping) -> Preview:
    errors: list[str] = []
    for column in [
        mapping.id_column,
        mapping.name_column,
        mapping.first_name_column,
        mapping.last_name_column,
        mapping.email_column,
        mapping.wages_column,
        *mapping.hours_columns,
    ]:
        if column and column not in table.headers:
            raise ImportProblem(f"Column “{column}” is not in the file.")
    if not (mapping.id_column or mapping.name_column or mapping.first_name_column):
        raise ImportProblem("Choose the column that identifies each person (ID or name).")
    if not mapping.hours_columns and not mapping.wages_column:
        raise ImportProblem("Choose at least one hours column or the gross wages column.")

    lines: OrderedDict[str, ImportLine] = OrderedDict()
    for number, row in table.numbered():
        name = row.get(mapping.name_column, "") if mapping.name_column else ""
        if not name and (mapping.first_name_column or mapping.last_name_column):
            name = " ".join(
                p
                for p in [
                    row.get(mapping.first_name_column, ""),
                    row.get(mapping.last_name_column, ""),
                ]
                if p
            )
        ident = row.get(mapping.id_column, "") if mapping.id_column else ""
        email = row.get(mapping.email_column, "") if mapping.email_column else ""
        key = (ident or email or _norm(name)).strip().lower()
        if not key:
            errors.append(f"Row {number}: no ID or name, skipped.")
            continue
        if _norm(name) in {"total", "totals", "grand total"} or key in {"total", "totals"}:
            continue  # summary rows some payroll systems append
        try:
            hours = sum(
                (parse_hours(row.get(col, "")) for col in mapping.hours_columns),
                Decimal("0.00"),
            )
            wages = parse_cents(row.get(mapping.wages_column, "")) if mapping.wages_column else 0
        except ParseError as exc:
            errors.append(f"Row {number}: {exc}")
            continue
        line = lines.get(key)
        if line is None:
            line = lines[key] = ImportLine(key=ident, name=name, email=email)
        line.name = line.name or name
        line.email = line.email or email
        line.hours += hours
        line.wages_cents += wages
        line.row_numbers.append(number)

    index = _member_index()
    for line in lines.values():
        if line.hours < 0 or line.wages_cents < 0:
            errors.append(f"{line.name or line.key}: totals cannot be negative.")
        ident = line.key.strip().lower()
        if ident and ident in index["payroll"]:
            line.member, line.match = index["payroll"][ident], "payroll ID"
        elif ident and ident in index["number"]:
            line.member, line.match = index["number"][ident], "member number"
        elif line.email and line.email.lower() in index["email"]:
            line.member, line.match = index["email"][line.email.lower()], "email"
        elif line.name and _norm(line.name) in index["name"]:
            line.member, line.match = index["name"][_norm(line.name)], "name"

    seen: dict[int, ImportLine] = {}
    for line in lines.values():
        if line.member:
            if line.member.pk in seen:
                errors.append(
                    f"{line.member.name} matches more than one person in the file "
                    f"(rows {seen[line.member.pk].row_numbers[0]} and {line.row_numbers[0]})."
                )
            seen[line.member.pk] = line
    return Preview(lines=list(lines.values()), errors=errors, row_count=len(table.rows))


def start_import(fy: FiscalYear, filename: str, raw: bytes, *, user=None) -> ImportBatch:
    if fy.is_locked:
        raise ImportProblem(f"{fy.label} has been decided; reopen it before importing hours.")
    text = decode(raw)
    table = read_table(text)
    return ImportBatch.objects.create(
        fiscal_year=fy,
        filename=filename[:255],
        content=text,
        mapping=guess_mapping(table.headers).as_dict(),
        row_count=len(table.rows),
        uploaded_by=user if getattr(user, "is_authenticated", False) else None,
    )


@transaction.atomic
def apply_import(
    batch: ImportBatch, mapping: Mapping, *, create_missing: bool, replace: bool
) -> Preview:
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    fy = batch.fiscal_year
    if batch.status != ImportStatus.PENDING:
        raise ImportProblem("This file has already been applied or discarded.")
    if fy.is_locked:
        raise ImportProblem(f"{fy.label} has been decided; reopen it before importing hours.")
    preview = build_preview(read_table(batch.content), mapping)
    if preview.errors:
        raise ImportProblem("Fix the problems listed before applying this file.")

    if create_missing:
        for line in preview.unmatched:
            line.member = Member.objects.create(
                name=line.name or line.key,
                payroll_id=line.key or None,
                email=line.email,
            )
            line.match = "new member"

    if replace:
        fy.patronage_records.all().delete()

    for line in preview.matched:
        record, created = PatronageRecord.objects.get_or_create(
            fiscal_year=fy,
            member=line.member,
            defaults={
                "hours": line.hours,
                "wages_cents": line.wages_cents,
                "source": RecordSource.IMPORT,
                "import_batch": batch,
                "included": line.member.status != MemberStatus.CANDIDATE,
            },
        )
        if not created:
            record.hours += line.hours
            record.wages_cents += line.wages_cents
            record.source = RecordSource.IMPORT
            record.import_batch = batch
            record.save()
        learns_id = line.key and not line.member.payroll_id
        if learns_id and not Member.objects.filter(payroll_id=line.key).exists():
            line.member.payroll_id = line.key
            line.member.save(update_fields=["payroll_id"])

    batch.status = ImportStatus.APPLIED
    batch.mapping = mapping.as_dict()
    batch.member_count = len(preview.matched)
    batch.total_hours = sum((line.hours for line in preview.matched), Decimal("0.00"))
    batch.total_wages_cents = sum(line.wages_cents for line in preview.matched)
    batch.applied_at = timezone.now()
    batch.save()
    return preview
