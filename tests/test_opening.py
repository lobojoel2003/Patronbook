from patronbook.coop.models import NoticeType
from patronbook.patronage.opening import parse_opening_balances


def test_parse_opening_balances(members):
    text = (
        "Member,Year,Held,Payout Year,Cash,Notice\n"
        'M-001,FY2020,"1,840.22",2025,460.06,qualified\n'
        "Ben Brooks,2021,2210.00,,,nonqualified\n"
        "member3@example.coop,2021,10,2026,,\n"
        "Nobody,2021,10,2026,,\n"
        "M-001,2020,5,2025,,\n"
        "E002,2019,0,2024,,\n"
        "E002,2019,abc,2024,,\n"
        "E002,2022,5,2020,,\n"
    )
    preview = parse_opening_balances(text)
    assert [(r.member.name, r.year, r.retained_cents) for r in preview.rows] == [
        ("Ana Alvarez", 2020, 184_022),
        ("Ben Brooks", 2021, 221_000),
        ("Cleo Chen", 2021, 1_000),
    ]
    assert preview.rows[0].cash_cents == 46_006
    assert preview.rows[1].due_year is None
    assert preview.rows[1].notice_type == NoticeType.NONQUALIFIED
    assert preview.total_cents == 406_022
    assert len(preview.errors) == 5
    assert any("no member matches" in e for e in preview.errors)
    assert any("already has a row" in e for e in preview.errors)
    assert any("more than zero" in e for e in preview.errors)
    assert any("before the allocation year" in e for e in preview.errors)


def test_opening_balances_need_core_columns(db):
    preview = parse_opening_balances("who,amount\nx,1\n")
    assert preview.rows == []
    assert "member" in preview.errors[0] and "year" in preview.errors[0]
