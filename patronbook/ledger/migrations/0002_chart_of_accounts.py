"""Seed the six accounts Patronbook posts to. Names and codes can be changed in Settings."""

from django.db import migrations

ACCOUNTS = [
    ("cash", "asset", "1000", "Operating cash", "Checking", "090"),
    (
        "patronage_payable",
        "liability",
        "2150",
        "Patronage dividends payable",
        "Patronage Dividends Payable",
        "815",
    ),
    ("collective_reserve", "equity", "3100", "Collective reserve", "Collective Reserve", "961"),
    (
        "member_capital",
        "equity",
        "3200",
        "Members' internal capital accounts",
        "Member Capital Accounts",
        "965",
    ),
    (
        "net_margin",
        "equity",
        "3900",
        "Net margin to allocate",
        "Retained Earnings",
        "960",
    ),
    (
        "opening_balance",
        "equity",
        "3999",
        "Opening balance equity",
        "Opening Balance Equity",
        "970",
    ),
]


def seed(apps, schema_editor):
    LedgerAccount = apps.get_model("ledger", "LedgerAccount")
    for role, kind, code, name, external_name, external_code in ACCOUNTS:
        LedgerAccount.objects.update_or_create(
            role=role,
            defaults={
                "kind": kind,
                "code": code,
                "name": name,
                "external_name": external_name,
                "external_code": external_code,
            },
        )


def unseed(apps, schema_editor):
    apps.get_model("ledger", "LedgerAccount").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
