# Changelog

All notable changes to Patronbook are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Each release also carries a
build number: the run number of the release workflow that produced it, shown in the
footer of every page, in `/healthz`, and in the release's `build-info.json`.

## [Unreleased]

## [1.0.0] - 2026-12-16

The first release: the full yearly patronage cycle for a worker cooperative, from payroll
hours to member statements, journal entries and Form 1099-PATR data.

### Added

- **Fiscal years** with net margin, patronage basis (hours, wages or a blend) and
  qualified or nonqualified written notices. Dates follow the co-op's fiscal year end.
- **Payroll import** from CSV: comma, semicolon or tab separated; UTF-8 or Windows
  encoding; hours as decimals or `hh:mm`; several hour columns summed; one row per pay
  period or per person. Columns are guessed and can be corrected before anything is saved.
  People are matched by payroll ID, member number, email or name, and new members can be
  created from the file.
- **Allocation options** compared side by side: individual/collective split, cash
  percentage and years held. New years start with the co-op's default plus two variations.
- **One-page options sheet** for the member vote, printable and as a PDF, with totals,
  a per-1,000-hours example, a ballot row and a per-member appendix.
- **Exact allocation arithmetic** in integer cents with fractions: the collective reserve
  and member allocations always add back to the net margin, member allocations always
  add up to the pool (largest-remainder method), and cash portions round up so no member
  is paid less than the stated percentage.
- **Double-entry ledger** with a member sub-ledger. Adopting an option, paying the cash
  portion, paying out retained amounts and bringing over opening balances each post one
  balanced journal entry. Entries are immutable; a decision is undone by a reversing entry.
- **Capital accounts** per member, tracked by allocation year with a planned payout year.
  Loss allocations reduce the amounts due soonest first.
- **Payouts** of retained patronage that has come due, in a batch or for one member
  (for example when someone leaves).
- **Opening balances** imported from an earlier spreadsheet.
- **Member statements** in plain language, on screen and as PDF: allocated this year,
  paid in cash, still held, and the year it is planned to be paid, with the arithmetic
  shown and an explanation that a capital account is not a bank account. Download every
  statement for a year as one ZIP file.
- **Member portal**: members sign in to see only their own statements. Staff invite them
  by email.
- **Exports**: journal entries for QuickBooks Online and Xero (per member or summarised),
  Form 1099-PATR data by tax year (Box 1 and Box 5, with missing TIN/address flagged),
  member balances and allocation detail as CSV.
- **Payment deadline** tracking: the cash portion is due within 8½ months of year end.
- Light and dark themes, print styles and accessible charts.
- Docker image, docker-compose file, health check endpoint and a demo data command.
- CI on GitHub Actions (lint, tests on PostgreSQL with Python 3.12 and 3.13, package and
  container builds with a smoke test), CodeQL, Dependabot, and a tag-driven release
  workflow publishing the wheel, checksums and a multi-architecture image to GHCR.

[Unreleased]: https://github.com/lobojoel2003/Patronbook/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/lobojoel2003/Patronbook/releases/tag/v1.0.0
