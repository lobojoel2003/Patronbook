# How Patronbook does the accounting

This page is for the bookkeeper, treasurer or accountant who needs to know exactly what
Patronbook writes to its ledger and how that maps to your books.

Patronbook is **not** a general ledger. It keeps a small double-entry ledger for the
accounts that patronage touches, with a sub-ledger per member, and exports journal
entries for QuickBooks Online or Xero so your main books stay the system of record.

## Money is exact

* Every amount is stored in **integer cents**. Percentages are **basis points**
  (1% = 100). Hours are decimals with two places.
* All division happens on exact fractions. Rounding happens in exactly three places:
  1. The members' pool is the net margin times the individual share, **rounded half up to
     the cent**. The collective reserve gets the rest, so the two always add back to the
     net margin.
  2. The pool is split by patronage using the **largest-remainder method**, so member
     allocations always add up to the pool to the cent. Ties go to the lower member ID.
  3. Each member's cash portion is **rounded up** to the cent, so nobody is paid less
     than the stated percentage. This protects the 20% minimum for qualified notices.

## Patronage basis

| Basis | Each member's share |
|---|---|
| Hours | member hours ÷ total hours |
| Wages | member gross wages ÷ total gross wages |
| Blend | *w* × hours share + (1 − *w*) × wages share, with *w* set per year |

Only patronage records marked **counted** take part. Candidates imported from payroll are
not counted by default.

## The chart of accounts

Patronbook posts to six accounts. Rename them, renumber them and map them to your
QuickBooks account names and Xero account codes in **Settings**.

| Purpose | Type | Default | Sub-ledger |
|---|---|---|---|
| Operating cash | Asset | 1000 | — |
| Patronage dividends payable | Liability | 2150 | per member |
| Collective reserve | Equity | 3100 | — |
| Members' internal capital accounts | Equity | 3200 | per member |
| Net margin to allocate (retained earnings) | Equity | 3900 | — |
| Opening balance equity | Equity | 3999 | — |

## What each action posts

Debits are positive and credits negative in the ledger; exports show them in separate
columns (QuickBooks) or as signed amounts (Xero).

### Adopting an option (dated the last day of the fiscal year)

| Account | Debit | Credit |
|---|---|---|
| Net margin to allocate | net margin | |
| Collective reserve | | collective share |
| Patronage dividends payable — *each member* | | cash portion |
| Members' capital accounts — *each member* | | amount held |

For a **loss year** the same entry runs the other way: the loss is charged to the
collective reserve and to members' capital accounts by patronage, with no cash.

### Paying the cash portion (dated the payment date)

| Account | Debit | Credit |
|---|---|---|
| Patronage dividends payable — *each member* | cash portion | |
| Operating cash | | total cash |

### Paying out retained patronage (dated the payment date)

| Account | Debit | Credit |
|---|---|---|
| Members' capital accounts — *each member* | amount paid out | |
| Operating cash | | total paid |

### Bringing over opening balances

| Account | Debit | Credit |
|---|---|---|
| Opening balance equity | total | |
| Members' capital accounts — *each member* | | amount held |

### Reopening a decision

Before the cash portion is paid and before anything is paid out, a decision can be
reopened. Patronbook posts a **reversing entry** dated the day you choose, removes the
frozen allocation records, and lets you change hours or options and decide again. Posted
entries are never edited or deleted.

## Capital accounts and the payout schedule

Each adopted year creates one **tranche** per member: the amount held and its planned
payout year (the fiscal year plus the years held). A member's balance is the sum of their
tranches less payouts. Losses are charged against the tranches due **soonest** first. If
a loss is larger than everything held, the member's account shows a deficit that future
allocations make up.

The ledger and the tranches are checked against each other in the test suite: for every
member, the capital account balance in the ledger equals the sum of what each tranche
still holds.

## Taxes and Form 1099-PATR

Patronbook prepares data; your tax preparer or filing software files the forms.

* **Qualified written notice** (the usual case for worker co-ops): members are taxed on
  the whole allocation in the year the notice is issued, and at least **20%** must be paid
  in cash ([IRC §1388(c)](https://www.law.cornell.edu/uscode/text/26/1388)). Patronbook
  refuses to adopt an option below 20% cash for a qualified year.
* **Nonqualified written notice**: members are taxed on the cash now and on the held part
  when it is paid out.
* The cash portion and written notices are due within **8½ months** after the end of the
  fiscal year ([IRC §1382(d)](https://www.law.cornell.edu/uscode/text/26/1382)).
  Patronbook shows the deadline and warns if the recorded payment date is later.

The 1099-PATR export is by **tax year** (the calendar year the cash portion was paid):

| Box | What Patronbook puts there |
|---|---|
| 1 — Patronage dividends | cash paid + stated amount of qualified notices issued that year |
| 4 — Federal income tax withheld | 0 (backup withholding is not tracked) |
| 5 — Redemption of nonqualified notices | payouts that year from nonqualified tranches |

A recipient is flagged "file required" when Box 1 is $10 or more or Box 5 is not zero.
Missing taxpayer IDs and addresses are flagged so you can fix them before filing.

## Importing into QuickBooks Online

1. **Exports → QuickBooks CSV**, for one fiscal year or a date range.
2. In QuickBooks: **Settings → Import data → Journal entries**, upload the file and map
   the columns: Journal No, Journal Date, Account, Debits, Credits, Description, Name, Memo.
3. The **Name** column holds the member's name. Choose **One line per account** instead if
   your books keep a single capital account rather than one per member.

## Importing into Xero

1. **Exports → Xero CSV**.
2. In Xero: **Accounting → Manual journals → Import**.
3. Amounts are signed (positive debit, negative credit). Members are sent as the tracking
   option of a tracking category called **Member**; create it first, or choose
   **One line per account**.
