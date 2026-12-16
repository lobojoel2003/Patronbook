<p align="center">
  <img src="docs/images/banner.svg" alt="Patronbook: patronage and capital accounts for worker cooperatives" width="100%">
</p>

<p align="center">
  <a href="https://github.com/lobojoel2003/Patronbook/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/lobojoel2003/Patronbook/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/lobojoel2003/Patronbook/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/lobojoel2003/Patronbook?sort=semver&color=1f6f4a"></a>
  <a href="https://github.com/lobojoel2003/Patronbook/pkgs/container/patronbook"><img alt="Container image" src="https://img.shields.io/badge/ghcr.io-patronbook-1f6f4a?logo=docker&logoColor=white"></a>
  <img alt="Python 3.12 | 3.13" src="https://img.shields.io/badge/python-3.12%20%7C%203.13-3776ab?logo=python&logoColor=white">
  <img alt="Django 5.2 LTS" src="https://img.shields.io/badge/django-5.2%20LTS-0c4b33?logo=django&logoColor=white">
  <a href="LICENSE"><img alt="License: AGPL v3" src="https://img.shields.io/badge/license-AGPL--3.0-blue"></a>
</p>

**Patronbook** keeps the books for the part of a worker cooperative that ordinary
accounting software doesn't: sharing each year's surplus by patronage, holding part of
it in every member's internal capital account, and paying it back years later. It
replaces the home-made spreadsheet that sits next to QuickBooks or Xero, and it gives
every member a plain statement of what the co-op owes them.

<p align="center">
  <img src="docs/images/dashboard.png" alt="Patronbook dashboard showing money held in member capital accounts, the collective reserve, amounts due for payout and a chart of money held by planned payout year" width="100%">
</p>

## Contents

- [Why Patronbook](#why-patronbook)
- [How it works](#how-it-works)
- [Features](#features)
- [Quick start](#quick-start)
- [The yearly cycle](#the-yearly-cycle)
- [Accounting and tax](#accounting-and-tax)
- [Development](#development)
- [Versions, builds and releases](#versions-builds-and-releases)
- [Security, contributing and licence](#security-contributing-and-licence)

## Why Patronbook

In a worker co-op, each year's surplus is shared by **patronage**, usually hours worked.
Part goes to a **collective reserve** and part to each member's **internal capital
account**, and only some of a member's share is paid in cash; the rest is held for
years. Co-ops track this in spreadsheets next to their accounting software, and members
often cannot see what the co-op owes them.

- The 2025 State of the Sector census counted 820 worker co-ops and democratic
  workplaces and estimates closer to 1,300 firms employing 16,000 workers
  ([Co-op News](https://www.thenews.coop/worker-co-ops-rising-in-the-usa/)).
- Every year each co-op decides the split between individual and collective accounts,
  how much is paid in cash, and when retained amounts are paid out, which some co-ops do
  after 5 to 7 years ([ICA Group](https://www.icagroup.org/blog/unlocking-the-power-of-internal-capital-accounts-a-practical-guide-for-worker-co-ops)).
  Members owe tax on allocations they did not receive in cash, and often misread the
  word "account".
- At least 20% of a patronage dividend must be paid in cash so members can pay that tax
  ([GEO](https://geo.coop/story/how-worker-co-ops-decide-share-profits)).

The sector's own tool is a 2016 Excel
[Patronage Calculation Template](https://institute.coop/resources/patronage-calculation-template),
described as a simplified illustration. General accounting software has no per-member
capital account that runs across years. Patronbook is built for exactly that job, and
nothing else.

## How it works

<p align="center">
  <img src="docs/images/how-it-works.svg" alt="Diagram: the net margin is split between the collective reserve and members' allocations by patronage; each allocation is partly paid in cash now and partly held in the member's capital account until a planned payout year" width="100%">
</p>

## Features

### Compare options on one page the members can vote on

Enter the year's net margin, import hours from payroll, and Patronbook lays out each
option side by side: the individual/collective split, the cash percentage, how long the
rest is held, what each choice means per 1,000 hours worked and for every member. Print
it or hand out the PDF, with a ballot row at the bottom.

<p align="center">
  <img src="docs/images/options-sheet.png" alt="One-page options sheet comparing three allocation options: 60/40 with 20% cash, 60/40 with 30% cash and 70/30 with 20% cash, with a stacked bar for each and a per-member table" width="100%">
</p>

### A plain statement for every member

Allocated this year, paid in cash, still held, and the year it will be paid, with the
arithmetic shown step by step and a clear note that a capital account is not a bank
account. Members sign in to see only their own; bookkeepers download every statement for
a year as one ZIP of PDFs.

<table>
  <tr>
    <td width="62%"><img src="docs/images/member-statement.png" alt="A member's statement on screen: allocated, paid in cash, still held, total capital account, how the allocation was worked out, a chart of planned payouts and a year-by-year history"></td>
    <td width="38%"><img src="docs/images/statement-pdf-1.png" alt="The same statement as a PDF"></td>
  </tr>
</table>

### The whole year in six steps

Net margin, patronage, options, the members' decision, the cash portion (with the 8½-month
deadline) and statements. Each step that moves money posts one balanced journal entry.

<p align="center">
  <img src="docs/images/fiscal-year.png" alt="Fiscal year page with a six-step checklist and the options at a glance" width="100%">
</p>

### Everything else a bookkeeper needs

| | |
|---|---|
| **Payroll import** | CSV from any payroll system: comma, semicolon or tab; UTF-8 or Windows; hours as `38.5` or `38:30`; several hour columns summed; one row per pay period or per person. Columns are guessed, shown for review, then applied. |
| **Exact money** | Integer cents and exact fractions. Allocations always add back to the net margin to the cent; cash portions round up so nobody gets less than the stated percentage. |
| **Double-entry ledger** | A member sub-ledger, immutable entries, reversals instead of edits, and a trial balance. |
| **Payouts** | See what is due by year and pay it in one batch, or pay out one member when they leave. Losses reduce the soonest payouts first. |
| **QuickBooks & Xero** | Journal-entry CSVs in each system's import format, per member or summarised, mapped to your own account names and codes. |
| **Form 1099-PATR** | Box 1 and Box 5 data by tax year, with missing taxpayer IDs and addresses flagged. |
| **Opening balances** | Bring over what members already hold from your old spreadsheet. |
| **Made for people** | Light and dark themes, print styles, keyboard-reachable charts with text alternatives. |

<table>
  <tr>
    <td><img src="docs/images/payouts.png" alt="Payouts page listing capital account amounts due this year"></td>
    <td><img src="docs/images/exports.png" alt="Exports page with QuickBooks, Xero and Form 1099-PATR data"></td>
  </tr>
  <tr>
    <td><img src="docs/images/members.png" alt="Members list with capital account balances and next payouts"></td>
    <td><img src="docs/images/dashboard-dark.png" alt="The dashboard in dark mode"></td>
  </tr>
</table>

## Quick start

### Try it with demo data

```bash
git clone https://github.com/lobojoel2003/Patronbook.git
cd Patronbook
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
export PATRONBOOK_DEBUG=1
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Open <http://127.0.0.1:8000> and sign in as **bookkeeper** / **patronbook-demo** to run
the co-op, or **dana@juniper.example** / **patronbook-demo** to see what a member sees.
The demo is a fictional bakery co-op with 14 people, five decided years, opening balances
from an old spreadsheet, payouts and an open year to vote on.

### Run it for your co-op with Docker

```bash
git clone https://github.com/lobojoel2003/Patronbook.git
cd Patronbook
cp .env.example .env        # set PATRONBOOK_SECRET_KEY, POSTGRES_PASSWORD, PATRONBOOK_ALLOWED_HOSTS
docker compose up -d
docker compose exec web python -m patronbook createsuperuser
```

Or run the published image directly against your own PostgreSQL:

```bash
docker run -d -p 8000:8000 \
  -e PATRONBOOK_SECRET_KEY=change-me \
  -e DATABASE_URL=postgres://user:password@db.example.coop/patronbook \
  -e PATRONBOOK_ALLOWED_HOSTS=patronbook.example.coop \
  ghcr.io/lobojoel2003/patronbook:1
```

See [docs/deployment.md](docs/deployment.md) for HTTPS, configuration, backups and
upgrades.

## The yearly cycle

1. **Open the year** (*Years → Open a new year*). Dates follow your fiscal year end;
   three starting options come from your defaults in *Settings*.
2. **Enter the net margin** from your year-end books: the patronage-sourced surplus (or
   loss) to allocate.
3. **Import hours** from a payroll CSV ([sample](docs/samples/payroll-register.csv)),
   check the preview, and apply. Untick anyone whose hours don't earn patronage.
4. **Compare options** and print the options sheet for the members' meeting.
5. **Record the decision.** Patronbook freezes each member's allocation and posts the
   journal entry. Until cash is paid you can reopen it, which posts a reversal.
6. **Pay the cash portion** within 8½ months of year end and record the date.
7. **Send statements**, import the journal entries into your books, and give your tax
   preparer the 1099-PATR data.
8. **In later years**, pay out what comes due from *Payouts*.

## Accounting and tax

Patronbook posts to six accounts (cash, patronage dividends payable, collective reserve,
members' capital accounts, net margin and opening balance equity) with a sub-ledger per
member. The full posting rules, rounding rules and import steps for QuickBooks Online and
Xero are in **[docs/accounting.md](docs/accounting.md)**.

- **Qualified written notices** require at least 20% in cash; Patronbook won't post an
  option below that. Members are taxed on the whole allocation in the year of the notice.
- **Nonqualified notices** are supported: the held part is taxed when it is paid out and
  reported in Box 5.
- The **1099-PATR** export is by tax year: Box 1 is the cash plus qualified notices issued
  that year; Box 5 is payouts of nonqualified notices.

> Patronbook prepares information and data; it is not tax or legal advice. Check your
> bylaws and talk to an accountant who knows cooperatives.

## Development

| | |
|---|---|
| Stack | Python 3.12+, Django 5.2 LTS, PostgreSQL 16, ReportLab for PDFs, WhiteNoise, gunicorn |
| Frontend | Server-rendered templates and one hand-written stylesheet; no JavaScript build step |
| Tests | pytest + pytest-django, run against PostgreSQL in CI, coverage gate 85% (currently ~96%) |
| Style | ruff for linting and formatting |

```
patronbook/
  money.py            integer cents, basis points, exact apportioning
  coop/               co-op settings, members, dashboard, invitations
  ledger/             double-entry ledger, trial balance, QuickBooks/Xero export
  patronage/          fiscal years, payroll import, allocation engine, workflow, 1099-PATR
    engine.py         the allocation arithmetic, free of Django
    services.py       adopt, pay, reopen, pay out, opening balances
  statements/         member statements and PDFs
  templates/, static/ the interface
tests/                140+ tests: engine, ledger, workflow, imports, exports, views
```

```bash
pip install -e ".[dev]"
ruff format . && ruff check .
pytest --cov
```

More in [CONTRIBUTING.md](CONTRIBUTING.md).

## Versions, builds and releases

Patronbook uses [Semantic Versioning](https://semver.org/). Every release also has a
**build number**: the run number of the release workflow that produced it. Both are shown
in the footer of every page and at `/healthz`:

```json
{"status": "ok", "version": "1.0.0", "build": "12", "commit": "4f9c2e1…"}
```

| Workflow | Runs on | Does |
|---|---|---|
| [CI](.github/workflows/ci.yml) | every push and pull request | ruff; tests on Python 3.12 and 3.13 against PostgreSQL 16; migration and deployment checks; builds the wheel, installs it and loads the demo; builds the Docker image and smoke-tests the container |
| [Release](.github/workflows/release.yml) | tags `vX.Y.Z` | checks the tag matches the code and changelog; reruns CI; publishes the wheel, sdist, `SHA256SUMS` and `build-info.json` on a GitHub Release; pushes a `linux/amd64` + `linux/arm64` image to GHCR tagged `X.Y.Z`, `X.Y`, `X`, `latest`, `build-N` and `sha-…` |
| [CodeQL](.github/workflows/codeql.yml) | pushes, pull requests, weekly | security analysis of the Python code and workflows |

Changes are listed in the [changelog](CHANGELOG.md); how to cut a release is in
[docs/releasing.md](docs/releasing.md).

## Security, contributing and licence

- Found a vulnerability? Please report it privately; see [SECURITY.md](SECURITY.md).
- Bug reports and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
  Please never share real member data in an issue.
- Patronbook is free software under the [GNU Affero General Public License v3.0 or
  later](LICENSE). If you run a modified version for others, you must offer them the
  source.
