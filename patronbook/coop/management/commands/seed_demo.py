"""Load a fictional bakery co-op with five years of history, for trying Patronbook out.

python manage.py seed_demo            # refuses to run if there is data already
python manage.py seed_demo --reset    # wipes members, years and the ledger first
"""

from __future__ import annotations

import datetime as dt
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from patronbook.coop.models import Cooperative, Member, MemberStatus
from patronbook.ledger.models import JournalEntry, JournalLine
from patronbook.patronage import services
from patronbook.patronage.models import (
    FiscalYear,
    ImportBatch,
    MemberAllocation,
    PatronageRecord,
    Redemption,
    Scenario,
)
from patronbook.patronage.payroll import Mapping, apply_import, start_import

PEOPLE = [
    # name, preferred, joined, status, left
    ("Dana Reyes", "", 2016, "active", None),
    ("Marcus Okafor", "", 2016, "active", None),
    ("Priya Natarajan", "", 2016, "active", None),
    ("Tomás Herrera", "Tomás", 2017, "active", None),
    ("Grace Liu", "", 2017, "active", None),
    ("Samuel Whitehorse", "Sam", 2018, "active", None),
    ("Aisha Bello", "", 2018, "active", None),
    ("Jonah Feldman", "", 2019, "former", 2024),
    ("Lucía Moreno", "", 2019, "active", None),
    ("Kwame Asante", "", 2020, "active", None),
    ("Hannah Kowalski", "", 2021, "active", None),
    ("Eli Navarro", "", 2022, "active", None),
    ("Mei Tanaka", "", 2023, "active", None),
    ("Rosa Delgado", "", 2025, "candidate", None),
]

STREETS = ["Alder", "Cedar", "Maple", "Pine", "Willow"]
MARGINS = [148_200_00, 162_750_00, 171_430_00, 158_900_00, 183_640_00]
CURRENT_MARGIN = 196_480_00


class Command(BaseCommand):
    help = "Load a demo co-op with members, five decided years and one open year."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing data first.")
        parser.add_argument(
            "--password",
            default="patronbook-demo",
            help="Password for the demo logins (default: patronbook-demo).",
        )

    def handle(self, *args, **options):
        if Member.objects.exists() or FiscalYear.objects.exists():
            if not options["reset"]:
                raise CommandError("There is data already. Use --reset to replace it.")
            self._reset()
        with transaction.atomic():
            self._seed(options["password"])

    def _reset(self):
        # Journal entries refuse .delete() one at a time; the demo reset clears them in bulk.
        with transaction.atomic():
            Redemption.objects.all().delete()
            FiscalYear.objects.update(adopted_scenario=None, allocation_entry=None, cash_entry=None)
            MemberAllocation.objects.all().delete()
            PatronageRecord.objects.all().delete()
            ImportBatch.objects.all().delete()
            Scenario.objects.all().delete()
            FiscalYear.objects.all().delete()
            JournalLine.objects.all().delete()
            JournalEntry.objects.all().delete()  # a bulk delete skips the per-entry guard
            Member.objects.all().delete()
            get_user_model().objects.filter(is_superuser=False).delete()

    def _seed(self, password: str):
        rng = random.Random(2016)  # noqa: S311 - repeatable demo data, not security
        today = timezone.localdate()
        current = today.year
        first = current - 5

        coop = Cooperative.load()
        coop.name = "Juniper Street Bakery Cooperative"
        coop.legal_name = "Juniper Street Bakery Cooperative, Inc."
        coop.ein = "00-0000000"
        coop.street = "418 Juniper Street"
        coop.city = "Springfield"
        coop.state = "OR"
        coop.postal_code = "97477"
        coop.phone = "(541) 555-0142"
        coop.contact_email = "finance@juniper.example"
        coop.default_individual_bp = 6_000
        coop.default_cash_bp = 2_000
        coop.default_retention_years = 5
        coop.save()

        User = get_user_model()
        admin, _ = User.objects.get_or_create(
            username="bookkeeper",
            defaults={"is_staff": True, "is_superuser": True, "first_name": "Bookkeeper"},
        )
        admin.is_staff = admin.is_superuser = True
        admin.email = "finance@juniper.example"
        admin.set_password(password)
        admin.save()

        members = []
        for i, (name, preferred, joined, status, left) in enumerate(PEOPLE, start=1):
            first_name = name.split()[0].lower()
            members.append(
                Member.objects.create(
                    name=name,
                    preferred_name=preferred,
                    member_number=f"M-{i:03d}",
                    payroll_id=f"E{100 + i}",
                    email=f"{first_name}@juniper.example",
                    status=status,
                    joined_on=dt.date(joined, rng.randint(1, 12), 1),
                    left_on=dt.date(left, 8, 31) if left else None,
                    tin=f"000-{rng.randint(10, 99)}-{rng.randint(1000, 9999)}" if i != 12 else "",
                    street=f"{rng.randint(100, 2999)} {rng.choice(STREETS)} St",
                    city="Springfield",
                    state="OR",
                    postal_code="97477",
                )
            )
        dana = members[0]
        member_user = User.objects.create_user(
            username="dana@juniper.example", email=dana.email, password=password, first_name="Dana"
        )
        dana.user = member_user
        dana.save()

        # Balances carried over from the spreadsheet the co-op used before Patronbook.
        opening = []
        for year in (first - 2, first - 1):
            for m in members[:7]:
                opening.append(
                    services.OpeningBalance(
                        member=m,
                        year=year,
                        retained_cents=rng.randint(9_000_00, 14_000_00),
                        due_year=year + 5,
                    )
                )
        services.record_opening_balances(opening, as_of=dt.date(first - 1, 12, 31), user=admin)

        def hours_for(m: Member, year: int) -> Decimal:
            joined = m.joined_on.year
            if joined > year or (m.left_on and m.left_on.year < year):
                return Decimal("0")
            base = rng.choice([1_480, 1_620, 1_760, 1_880, 1_960, 2_040, 2_080])
            if joined == year:
                base = base * (13 - m.joined_on.month) // 12
            if m.left_on and m.left_on.year == year:
                base = base * m.left_on.month // 12
            return Decimal(base) + Decimal(rng.choice([0, 15, 30, 45, 60, 75])) / 100

        for offset, margin in enumerate(MARGINS):
            year = first + offset
            fy = services.create_fiscal_year(year, net_margin_cents=margin)
            for m in members:
                if m.status == MemberStatus.CANDIDATE:
                    continue
                h = hours_for(m, year)
                if h:
                    PatronageRecord.objects.create(
                        fiscal_year=fy, member=m, hours=h, source="manual"
                    )
            chosen = fy.scenarios.get(label="B" if year == first + 2 else "A")
            services.adopt_scenario(fy, chosen, decided_on=dt.date(year + 1, 2, 20), user=admin)
            services.record_cash_payment(fy, paid_on=dt.date(year + 1, 3, 13), user=admin)

        # Pay out the tranches that came due before this year.
        for due in services.payouts_due(current - 1):
            services.record_redemptions(
                [(due.tranche.allocation, due.tranche.outstanding_cents)],
                paid_on=dt.date(due.tranche.due_year, 6, 30),
                note=f"Scheduled payout of FY{due.tranche.fiscal_year} retained patronage",
                user=admin,
            )
        # A member who left is paid part of their balance early, as the bylaws allow.
        jonah = members[7]
        account = services.capital_account(jonah)
        tranche = account.open_tranches[0]
        services.record_redemptions(
            [(tranche.allocation, tranche.outstanding_cents // 2)],
            paid_on=dt.date(current - 2, 10, 15),
            note="Departure: first half of capital account, per bylaws §7.3",
            user=admin,
        )

        # This year: hours imported from a payroll export, three options to vote on.
        fy = services.create_fiscal_year(current, net_margin_cents=CURRENT_MARGIN)
        lines = ["Employee ID,Employee Name,Pay Period End,Regular Hours,Overtime Hours,Gross Pay"]
        for m in members:
            if m.status == MemberStatus.FORMER:
                continue
            total = hours_for(m, current)
            periods = 26
            for p in range(periods):
                end = dt.date(current, 1, 9) + dt.timedelta(days=14 * p)
                regular = (total / periods).quantize(Decimal("0.01"))
                ot = Decimal(rng.choice([0, 0, 0, 1, 2])) + Decimal("0.5") * rng.randint(0, 1)
                pay = (regular + ot) * Decimal("27.40")
                lines.append(f'{m.payroll_id},{m.name},{end:%m/%d/%Y},{regular},{ot},"{pay:,.2f}"')
        raw = ("\n".join(lines) + "\n").encode()
        batch = start_import(fy, f"payroll-register-{current}.csv", raw, user=admin)
        apply_import(
            batch,
            Mapping(
                id_column="Employee ID",
                name_column="Employee Name",
                hours_columns=["Regular Hours", "Overtime Hours"],
                wages_column="Gross Pay",
            ),
            create_missing=False,
            replace=True,
        )

        self.stdout.write(self.style.SUCCESS("Demo co-op loaded."))
        self.stdout.write(f"  Bookkeeper login: bookkeeper / {password}")
        self.stdout.write(f"  Member login:     dana@juniper.example / {password}")
