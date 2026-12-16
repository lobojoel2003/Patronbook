from decimal import Decimal

import pytest

from patronbook.coop.models import Member, MemberStatus
from patronbook.patronage.models import ImportStatus, PatronageRecord
from patronbook.patronage.payroll import (
    ImportProblem,
    Mapping,
    apply_import,
    build_preview,
    decode,
    guess_mapping,
    read_table,
    start_import,
)

ADP_STYLE = """\
Employee ID,Employee Name,Pay Period End,Regular Hours,Overtime Hours,PTO Hours,Gross Pay
E001,Ana Alvarez,01/10/2025,80,2.5,8,"$2,200.00"
E001,Ana Alvarez,01/24/2025,79:30,0,0,"$2,180.25"
E002,Ben Brooks,01/10/2025,40,0,0,"$1,100.00"
E999,Zoe Newcomer,01/10/2025,20,0,0,$550.00
,,,,,,
Total,,,219.5,2.5,8,"$6,030.25"
"""


def test_guess_mapping_for_a_typical_export():
    table = read_table(ADP_STYLE)
    mapping = guess_mapping(table.headers)
    assert mapping.id_column == "Employee ID"
    assert mapping.name_column == "Employee Name"
    assert mapping.hours_columns == ["Regular Hours", "Overtime Hours"]
    assert mapping.wages_column == "Gross Pay"


def test_guess_prefers_a_total_column_and_split_names():
    mapping = guess_mapping(["First Name", "Last Name", "Email", "Regular Hrs", "Total Hours"])
    assert mapping.hours_columns == ["Total Hours"]
    assert mapping.first_name_column == "First Name"
    assert mapping.last_name_column == "Last Name"
    assert mapping.email_column == "Email"
    assert mapping.name_column == ""


def test_read_table_handles_delimiters_bom_and_duplicates():
    table = read_table("﻿Name;Hours;Hours\nAna;10;2\n")
    assert table.headers == ["Name", "Hours", "Hours (2)"]
    assert table.rows == [{"Name": "Ana", "Hours": "10", "Hours (2)": "2"}]
    assert read_table("Name\tHours\nAna\t5\n").rows[0]["Hours"] == "5"
    with pytest.raises(ImportProblem):
        read_table("   \n")


def test_decode_falls_back_to_windows_encoding():
    assert decode("Tomás".encode("cp1252")) == "Tomás"
    assert decode("﻿Name".encode()) == "Name"


def test_preview_aggregates_and_matches(members):
    table = read_table(ADP_STYLE)
    preview = build_preview(table, guess_mapping(table.headers))
    assert preview.errors == []
    assert preview.row_count == 5
    ana = next(line for line in preview.lines if line.key == "E001")
    assert ana.hours == Decimal("162.00")  # 80 + 2.5 + 79.5
    assert ana.wages_cents == 438_025
    assert ana.member == members[0] and ana.match == "payroll ID"
    assert [line.name for line in preview.unmatched] == ["Zoe Newcomer"]
    assert preview.total_hours == Decimal("222.00")
    assert len(preview.matched) == 2


def test_preview_matches_by_email_and_name(members):
    members[1].payroll_id = None
    members[1].save()
    text = "Name,Email,Hours\nSomeone,member2@example.coop,5\ncleo chen,,7\n"
    preview = build_preview(
        read_table(text), Mapping(name_column="Name", email_column="Email", hours_columns=["Hours"])
    )
    matches = {line.member.name: line.match for line in preview.matched}
    assert matches == {"Ben Brooks": "email", "Cleo Chen": "name"}


def test_preview_reports_problems(members):
    text = "ID,Hours\nE001,abc\n\nE001,5\n,3\nM-001,1\n"
    preview = build_preview(read_table(text), Mapping(id_column="ID", hours_columns=["Hours"]))
    assert any("Row 2" in e for e in preview.errors)
    assert any("Row 5" in e for e in preview.errors)  # numbers match the file, blank lines too
    assert any("more than one person" in e for e in preview.errors)


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        (Mapping(id_column="Nope", hours_columns=["Hours"]), "not in the file"),
        (Mapping(hours_columns=["Hours"]), "identifies each person"),
        (Mapping(id_column="ID"), "at least one hours"),
    ],
)
def test_preview_rejects_bad_mappings(db, mapping, message):
    with pytest.raises(ImportProblem, match=message):
        build_preview(read_table("ID,Hours\n1,2\n"), mapping)


def test_negative_totals_are_errors(members):
    preview = build_preview(
        read_table("ID,Hours\nE001,(5)\n"), Mapping(id_column="ID", hours_columns=["Hours"])
    )
    assert any("negative" in e for e in preview.errors)


def test_apply_import_replaces_and_creates(fiscal_year, members):
    members[2].status = MemberStatus.CANDIDATE
    members[2].payroll_id = "E003"
    members[2].save()
    text = ADP_STYLE + "E003,Cleo Chen,01/10/2025,12,0,0,$300.00\n"
    batch = start_import(fiscal_year, "payroll.csv", text.encode())
    assert batch.status == ImportStatus.PENDING and batch.row_count == 6
    preview = apply_import(
        batch, Mapping.from_dict(batch.mapping), create_missing=True, replace=True
    )
    batch.refresh_from_db()
    assert batch.status == ImportStatus.APPLIED
    assert batch.member_count == 4
    records = {r.member.name: r for r in fiscal_year.patronage_records.all()}
    assert set(records) == {"Ana Alvarez", "Ben Brooks", "Cleo Chen", "Zoe Newcomer"}
    assert records["Ana Alvarez"].hours == Decimal("162.00")
    assert records["Cleo Chen"].included is False  # candidates are not counted
    assert Member.objects.get(name="Zoe Newcomer").payroll_id == "E999"
    assert any(line.match == "new member" for line in preview.lines)
    with pytest.raises(ImportProblem, match="already been applied"):
        apply_import(batch, Mapping.from_dict(batch.mapping), create_missing=False, replace=True)


def test_apply_import_adds_to_existing_hours(fiscal_year, members):
    batch = start_import(fiscal_year, "more.csv", b"ID,Hours\nE001,10\nE042,5\n")
    apply_import(
        batch, Mapping(id_column="ID", hours_columns=["Hours"]), create_missing=False, replace=False
    )
    ana = PatronageRecord.objects.get(fiscal_year=fiscal_year, member=members[0])
    assert ana.hours == Decimal("1810.00")
    assert not Member.objects.filter(payroll_id="E042").exists()


def test_apply_import_learns_payroll_ids(fiscal_year, members):
    members[1].payroll_id = None
    members[1].save()
    batch = start_import(fiscal_year, "x.csv", b"Emp ID,Name,Hours\nP-77,Ben Brooks,8\n")
    apply_import(
        batch,
        Mapping(id_column="Emp ID", name_column="Name", hours_columns=["Hours"]),
        create_missing=False,
        replace=True,
    )
    members[1].refresh_from_db()
    assert members[1].payroll_id == "P-77"


def test_apply_import_refuses_files_with_errors(fiscal_year, members):
    batch = start_import(fiscal_year, "bad.csv", b"ID,Hours\nE001,abc\n")
    with pytest.raises(ImportProblem, match="Fix the problems"):
        apply_import(
            batch,
            Mapping(id_column="ID", hours_columns=["Hours"]),
            create_missing=False,
            replace=True,
        )


def test_locked_years_refuse_imports(adopted_year):
    with pytest.raises(ImportProblem, match="decided"):
        start_import(adopted_year, "x.csv", b"ID,Hours\n1,2\n")
