import datetime as dt

import pytest

from patronbook.ledger.models import AccountRole, EntryKind, JournalEntry, LedgerAccount
from patronbook.ledger.services import (
    LedgerError,
    Line,
    account_balance,
    accounts_by_role,
    ledger_is_balanced,
    member_capital_balances,
    post_entry,
    reverse_entry,
    trial_balance,
)

DAY = dt.date(2025, 12, 31)


def test_chart_of_accounts_is_seeded(db):
    accounts = accounts_by_role()
    assert set(accounts) == set(AccountRole.values)
    assert accounts[AccountRole.MEMBER_CAPITAL].is_member_ledger
    assert accounts[AccountRole.MEMBER_CAPITAL].is_credit_normal
    assert not accounts[AccountRole.CASH].is_credit_normal
    assert str(accounts[AccountRole.CASH]) == "1000 Operating cash"


def test_missing_account_is_reported(db):
    LedgerAccount.objects.filter(role=AccountRole.OPENING_BALANCE).delete()
    with pytest.raises(LedgerError, match="incomplete"):
        accounts_by_role()


def test_post_balanced_entry(members):
    entry = post_entry(
        date=DAY,
        kind=EntryKind.OPENING,
        memo="Opening",
        lines=[
            Line(AccountRole.MEMBER_CAPITAL, -1000, member=members[0], description="x"),
            Line(AccountRole.OPENING_BALANCE, 1000),
            Line(AccountRole.CASH, 0),  # zero lines are dropped
        ],
    )
    assert entry.lines.count() == 2
    assert entry.number.startswith("PB-")
    assert entry.total_debits == 1000
    assert str(entry).startswith("PB-")
    assert account_balance(AccountRole.MEMBER_CAPITAL) == 1000
    assert account_balance(AccountRole.MEMBER_CAPITAL, member=members[0]) == 1000
    assert account_balance(AccountRole.MEMBER_CAPITAL, as_of=dt.date(2025, 1, 1)) == 0
    assert member_capital_balances() == {members[0].pk: 1000}
    assert ledger_is_balanced()
    line = entry.lines.first()
    assert line.credit_cents == 1000 and line.debit_cents == 0
    assert str(line)


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ([Line(AccountRole.CASH, 100)], "at least two"),
        (
            [Line(AccountRole.CASH, 100), Line(AccountRole.COLLECTIVE_RESERVE, -99)],
            "does not balance",
        ),
        (
            [Line(AccountRole.MEMBER_CAPITAL, -100), Line(AccountRole.CASH, 100)],
            "must name a member",
        ),
    ],
)
def test_unbalanced_or_invalid_entries_are_refused(db, lines, message):
    with pytest.raises(LedgerError, match=message):
        post_entry(date=DAY, kind=EntryKind.OPENING, memo="x", lines=lines)
    assert not JournalEntry.objects.exists()


def test_member_not_allowed_on_company_accounts(members):
    with pytest.raises(LedgerError, match="must not name"):
        post_entry(
            date=DAY,
            kind=EntryKind.OPENING,
            memo="x",
            lines=[
                Line(AccountRole.CASH, 100, member=members[0]),
                Line(AccountRole.COLLECTIVE_RESERVE, -100),
            ],
        )


def test_entries_cannot_be_deleted_only_reversed(db):
    entry = post_entry(
        date=DAY,
        kind=EntryKind.OPENING,
        memo="x",
        lines=[Line(AccountRole.CASH, 500), Line(AccountRole.COLLECTIVE_RESERVE, -500)],
    )
    with pytest.raises(LedgerError):
        entry.delete()
    reversal = reverse_entry(entry, date=DAY, memo="oops")
    entry.refresh_from_db()
    assert entry.is_reversed
    assert reversal.reverses == entry
    assert account_balance(AccountRole.CASH) == 0
    with pytest.raises(LedgerError, match="already been reversed"):
        reverse_entry(entry, date=DAY, memo="again")
    with pytest.raises(LedgerError, match="cannot itself"):
        reverse_entry(reversal, date=DAY, memo="again")


def test_trial_balance(db):
    post_entry(
        date=DAY,
        kind=EntryKind.OPENING,
        memo="x",
        lines=[Line(AccountRole.CASH, 700), Line(AccountRole.COLLECTIVE_RESERVE, -700)],
    )
    rows = {r.account.role: r for r in trial_balance()}
    assert rows[AccountRole.CASH].debit_cents == 700
    assert rows[AccountRole.COLLECTIVE_RESERVE].credit_cents == 700
    assert rows[AccountRole.COLLECTIVE_RESERVE].natural_cents == 700
    assert sum(r.debit_cents for r in rows.values()) == sum(r.credit_cents for r in rows.values())
    assert all(r.debit_cents == 0 for r in trial_balance(as_of=dt.date(2020, 1, 1)))
