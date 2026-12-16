"""Journal entries in the shapes QuickBooks Online and Xero import."""

from __future__ import annotations

import csv
import io
from collections import OrderedDict
from collections.abc import Iterable

from patronbook.coop.models import Cooperative
from patronbook.ledger.models import JournalEntry
from patronbook.money import cents_to_decimal_str

QUICKBOOKS_HEADERS = [
    "Journal No",
    "Journal Date",
    "Account",
    "Debits",
    "Credits",
    "Description",
    "Name",
    "Memo",
]

XERO_HEADERS = [
    "*Narration",
    "*Date",
    "Description",
    "*AccountCode",
    "*TaxRate",
    "*Amount",
    "TrackingName1",
    "TrackingOption1",
]


def _entry_lines(entry: JournalEntry, *, summarize: bool):
    """Yield (account, member, amount, description) tuples for one entry.

    With ``summarize``, member detail is rolled up to one line per account, which suits
    books that keep a single capital account rather than one per member.
    """
    lines = list(entry.lines.all())
    if not summarize:
        for line in lines:
            yield line.account, line.member, line.amount_cents, line.description
        return
    totals: OrderedDict[int, list] = OrderedDict()
    for line in lines:
        bucket = totals.setdefault(line.account_id, [line.account, 0])
        bucket[1] += line.amount_cents
    for account, amount in totals.values():
        if amount:
            yield account, None, amount, account.name


def _prefetched(entries: Iterable[JournalEntry]):
    if hasattr(entries, "prefetch_related"):
        entries = entries.prefetch_related("lines__account", "lines__member").order_by("date", "id")
    return entries


def quickbooks_csv(entries: Iterable[JournalEntry], *, summarize: bool = False) -> str:
    coop = Cooperative.load()
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(QUICKBOOKS_HEADERS)
    for entry in _prefetched(entries):
        for account, member, amount, description in _entry_lines(entry, summarize=summarize):
            writer.writerow(
                [
                    entry.number,
                    entry.date.strftime(coop.export_date_format),
                    account.external_name,
                    cents_to_decimal_str(amount) if amount > 0 else "",
                    cents_to_decimal_str(-amount) if amount < 0 else "",
                    description,
                    member.name if member else "",
                    entry.memo,
                ]
            )
    return out.getvalue()


def xero_csv(entries: Iterable[JournalEntry], *, summarize: bool = False) -> str:
    coop = Cooperative.load()
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(XERO_HEADERS)
    for entry in _prefetched(entries):
        for account, member, amount, description in _entry_lines(entry, summarize=summarize):
            writer.writerow(
                [
                    f"{entry.number} {entry.memo}"[:255],
                    entry.date.strftime(coop.export_date_format),
                    description,
                    account.external_code,
                    coop.xero_tax_rate,
                    cents_to_decimal_str(amount),
                    "Member" if member else "",
                    member.name if member else "",
                ]
            )
    return out.getvalue()
