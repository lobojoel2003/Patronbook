from __future__ import annotations

from django import forms
from django.contrib.auth.forms import PasswordResetForm

from patronbook.coop.fields import PercentField
from patronbook.coop.models import Cooperative, Member
from patronbook.ledger.models import LedgerAccount


class MemberForm(forms.ModelForm):
    class Meta:
        model = Member
        fields = [
            "name",
            "preferred_name",
            "email",
            "status",
            "member_number",
            "payroll_id",
            "joined_on",
            "left_on",
            "tin",
            "street",
            "city",
            "state",
            "postal_code",
            "notes",
        ]
        widgets = {
            "joined_on": forms.DateInput(attrs={"type": "date"}),
            "left_on": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
            "tin": forms.TextInput(attrs={"autocomplete": "off"}),
            "state": forms.TextInput(attrs={"size": 2, "maxlength": 2}),
        }

    def clean_member_number(self):
        return self.cleaned_data["member_number"] or None

    def clean_payroll_id(self):
        return self.cleaned_data["payroll_id"] or None

    def clean_state(self):
        return self.cleaned_data["state"].upper()

    def clean(self):
        data = super().clean()
        joined, left = data.get("joined_on"), data.get("left_on")
        if joined and left and left < joined:
            self.add_error("left_on", "The date a member left cannot be before they joined.")
        return data


class CooperativeForm(forms.ModelForm):
    default_individual_bp = PercentField(
        label="Share to individual accounts (%)",
        help_text="The rest goes to the collective reserve. 60 means a 60/40 split.",
    )
    default_cash_bp = PercentField(
        label="Cash portion (%)",
        help_text="Share of each member's allocation paid in cash. "
        "At least 20 for qualified notices.",
    )
    default_hours_weight_bp = PercentField(
        label="Weight on hours for a blended basis (%)",
        help_text="Only used when the basis is a blend of hours and wages.",
    )

    class Meta:
        model = Cooperative
        fields = [
            "name",
            "legal_name",
            "ein",
            "street",
            "city",
            "state",
            "postal_code",
            "phone",
            "contact_email",
            "fiscal_year_end_month",
            "fiscal_year_end_day",
            "default_basis",
            "default_hours_weight_bp",
            "default_individual_bp",
            "default_cash_bp",
            "default_retention_years",
            "default_notice_type",
            "export_date_format",
            "xero_tax_rate",
        ]

    def clean_state(self):
        return self.cleaned_data["state"].upper()


class LedgerAccountForm(forms.ModelForm):
    class Meta:
        model = LedgerAccount
        fields = ["code", "name", "external_name", "external_code"]


LedgerAccountFormSet = forms.modelformset_factory(
    LedgerAccount, form=LedgerAccountForm, extra=0, can_delete=False
)


class InviteForm(PasswordResetForm):
    """Send a set-your-password link to one member's new login.

    Django's reset form skips logins without a usable password, which is exactly what a
    fresh invitation has, so this form names its one recipient instead.
    """

    def __init__(self, *args, invitee, **kwargs):
        self.invitee = invitee
        super().__init__(*args, **kwargs)

    def get_users(self, email):
        return [self.invitee] if self.invitee.is_active else []
