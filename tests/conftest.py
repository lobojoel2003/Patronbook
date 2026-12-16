from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

from patronbook.coop.models import Cooperative, Member
from patronbook.patronage import services
from patronbook.patronage.models import PatronageRecord


@pytest.fixture
def coop(db):
    coop = Cooperative.load()
    coop.name = "Test Bakery Cooperative"
    coop.ein = "12-3456789"
    coop.street = "1 Main St"
    coop.city = "Springfield"
    coop.state = "OR"
    coop.postal_code = "97477"
    coop.save()
    return coop


@pytest.fixture
def make_member(db):
    counter = {"n": 0}

    def make(name: str | None = None, **kwargs) -> Member:
        counter["n"] += 1
        n = counter["n"]
        defaults = {
            "name": name or f"Member {n}",
            "member_number": f"M-{n:03d}",
            "payroll_id": f"E{n:03d}",
            "email": f"member{n}@example.coop",
        }
        defaults.update(kwargs)
        return Member.objects.create(**defaults)

    return make


@pytest.fixture
def members(make_member):
    return [make_member("Ana Alvarez"), make_member("Ben Brooks"), make_member("Cleo Chen")]


@pytest.fixture
def fiscal_year(coop, members):
    """FY2025 with a $100,000.01 net margin and 1,800 / 1,200.5 / 333.33 hours."""
    fy = services.create_fiscal_year(2025, net_margin_cents=10_000_001)
    for member, hours in zip(members, ["1800", "1200.5", "333.33"], strict=True):
        PatronageRecord.objects.create(
            fiscal_year=fy, member=member, hours=Decimal(hours), source="manual"
        )
    return fy


@pytest.fixture
def adopted_year(fiscal_year):
    scenario = fiscal_year.scenarios.get(label="A")
    return services.adopt_scenario(fiscal_year, scenario, decided_on=dt.date(2026, 2, 1))


@pytest.fixture
def paid_year(adopted_year):
    return services.record_cash_payment(adopted_year, paid_on=dt.date(2026, 3, 1))


@pytest.fixture
def staff_user(db):
    return get_user_model().objects.create_user(
        username="bookkeeper", password="pw-for-tests", is_staff=True
    )


@pytest.fixture
def staff_client(client, staff_user, coop):
    client.force_login(staff_user)
    return client


@pytest.fixture
def member_user(members):
    user = get_user_model().objects.create_user(username="ana@example.coop", password="pw")
    member = members[0]
    member.user = user
    member.save()
    return user


@pytest.fixture
def member_client(client, member_user, coop):
    client.force_login(member_user)
    return client
