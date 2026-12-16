# Contributing to Patronbook

Thank you for helping worker co-ops keep honest, readable books. Bug reports from
bookkeepers and members are as valuable as code.

## Reporting a problem

Open an issue with what you did, what you expected and what happened. **Never paste real
member data, taxpayer IDs or payroll files.** Make a small fake example instead; the
`seed_demo` command creates a complete fictional co-op you can reproduce against.

If a number looks wrong, say which figure, which year and which option, and what you
expected it to be.

## Setting up

```bash
git clone https://github.com/lobojoel2003/Patronbook.git
cd Patronbook
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
export PATRONBOOK_DEBUG=1
python manage.py migrate
python manage.py seed_demo          # demo logins: bookkeeper / patronbook-demo
python manage.py runserver
```

SQLite is used when `DATABASE_URL` is unset. CI runs on PostgreSQL 16; to match it:

```bash
export DATABASE_URL=postgres://patronbook:patronbook@localhost:5432/patronbook
```

## Before you open a pull request

```bash
ruff format .
ruff check .
pytest --cov
python manage.py makemigrations --check --dry-run
```

* Keep money in integer cents and percentages in basis points. Never use `float` for
  money.
* Anything that changes a balance goes through `patronbook.ledger.services.post_entry`
  inside a transaction, and has a test showing the ledger still balances and matches the
  capital accounts.
* Write interface text for members first: plain words, no jargon they would have to look
  up. "Held in your capital account", not "retained patronage equity".
* Add a line to the `Unreleased` section of `CHANGELOG.md`.

## Screenshots

The README images come from the demo data:

```bash
python manage.py seed_demo --reset
python manage.py runserver 8000 &
node scripts/screenshots.mjs http://127.0.0.1:8000 docs/images
```

## Licence

Patronbook is licensed under the GNU Affero General Public License v3.0 or later. By
contributing you agree that your contributions are licensed the same way.
