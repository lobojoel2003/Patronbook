from __future__ import annotations

import datetime as dt

from django import forms
from django.utils import timezone

from patronbook.coop.fields import MoneyField, PercentField
from patronbook.coop.models import Member, PatronageBasis
from patronbook.patronage.models import FiscalYear, PatronageRecord, Scenario


def today() -> dt.date:
    return timezone.localdate()


class NewFiscalYearForm(forms.Form):
    year = forms.IntegerField(
        min_value=1900,
        max_value=2200,
        help_text="The calendar year the fiscal year ends in.",
    )
    net_margin_cents = MoneyField(
        label="Net margin",
        required=False,
        help_text="Patronage-sourced net margin. You can enter it later.",
    )

    def clean_year(self):
        year = self.cleaned_data["year"]
        if FiscalYear.objects.filter(year=year).exists():
            raise forms.ValidationError(f"FY{year} already exists.")
        return year


class FiscalYearForm(forms.ModelForm):
    net_margin_cents = MoneyField(
        label="Net margin available for allocation",
        required=False,
        help_text="Net margin from member patronage after any non-patronage income is set aside. "
        "A negative number records a loss.",
    )
    hours_weight_bp = PercentField(
        label="Weight on hours (%)",
        help_text="For a blended basis only: 50 means half hours, half wages.",
    )

    class Meta:
        model = FiscalYear
        fields = [
            "start_date",
            "end_date",
            "net_margin_cents",
            "basis",
            "hours_weight_bp",
            "notice_type",
            "notes",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", "The year must end after it starts.")
        basis = data.get("basis")
        if basis == PatronageBasis.HOURS:
            data["hours_weight_bp"] = 10_000
        elif basis == PatronageBasis.WAGES:
            data["hours_weight_bp"] = 0
        return data


class PatronageRecordForm(forms.ModelForm):
    wages_cents = MoneyField(label="Gross wages", required=False, allow_negative=False)

    class Meta:
        model = PatronageRecord
        fields = ["member", "hours", "wages_cents", "included"]

    def __init__(self, *args, fiscal_year: FiscalYear, **kwargs):
        super().__init__(*args, **kwargs)
        self.fiscal_year = fiscal_year
        taken = fiscal_year.patronage_records.exclude(pk=self.instance.pk).values("member")
        self.fields["member"].queryset = Member.objects.exclude(pk__in=taken)
        self.fields["hours"].widget.attrs.update({"inputmode": "decimal", "min": "0"})

    def clean_hours(self):
        hours = self.cleaned_data["hours"]
        if hours is not None and hours < 0:
            raise forms.ValidationError("Hours cannot be negative.")
        return hours

    def clean_wages_cents(self):
        return self.cleaned_data["wages_cents"] or 0


class ScenarioForm(forms.ModelForm):
    individual_bp = PercentField(
        label="To individual accounts (%)", help_text="The rest goes to the collective reserve."
    )
    cash_bp = PercentField(label="Paid in cash (%)", help_text="Of each member's allocation.")

    class Meta:
        model = Scenario
        fields = ["label", "name", "individual_bp", "cash_bp", "retention_years", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, fiscal_year: FiscalYear, **kwargs):
        super().__init__(*args, **kwargs)
        self.fiscal_year = fiscal_year

    def clean_label(self):
        label = self.cleaned_data["label"].strip().upper()
        clash = Scenario.objects.filter(fiscal_year=self.fiscal_year, label=label).exclude(
            pk=self.instance.pk
        )
        if clash.exists():
            raise forms.ValidationError(f"Option {label} already exists for this year.")
        return label


class AdoptForm(forms.Form):
    scenario = forms.ModelChoiceField(
        label="Option the members chose",
        queryset=Scenario.objects.none(),
        widget=forms.RadioSelect,
    )
    decided_on = forms.DateField(
        label="Date the members decided", widget=forms.DateInput(attrs={"type": "date"})
    )
    confirm = forms.BooleanField(
        label="Post the allocation to every member's capital account",
        help_text="This writes journal entries. You can reopen the year until the cash is paid.",
    )

    def __init__(self, *args, fiscal_year: FiscalYear, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scenario"].queryset = fiscal_year.scenarios.all()
        self.fields["scenario"].label_from_instance = lambda s: f"Option {s.label}: {s.summary}"
        self.fields["decided_on"].initial = today()


class DateActionForm(forms.Form):
    on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, label: str = "Date", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["on"].label = label
        self.fields["on"].initial = today()


class UploadForm(forms.Form):
    file = forms.FileField(
        label="Payroll export (CSV)",
        help_text="One row per person or per pay period. Up to 5 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv,text/plain"}),
    )


class MappingForm(forms.Form):
    id_column = forms.ChoiceField(label="Employee ID", required=False)
    name_column = forms.ChoiceField(label="Full name", required=False)
    first_name_column = forms.ChoiceField(label="First name", required=False)
    last_name_column = forms.ChoiceField(label="Last name", required=False)
    email_column = forms.ChoiceField(label="Email", required=False)
    hours_columns = forms.MultipleChoiceField(
        label="Hours that earn patronage",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Tick every column to add up, e.g. regular and overtime hours.",
    )
    wages_column = forms.ChoiceField(label="Gross wages", required=False)
    create_missing = forms.BooleanField(
        label="Add people who are not yet in Patronbook as new members", required=False
    )
    replace = forms.BooleanField(
        label="Replace hours already entered for this year",
        required=False,
        initial=True,
        help_text="Untick to add this file's hours to what is already there.",
    )

    def __init__(self, *args, headers: list[str], **kwargs):
        super().__init__(*args, **kwargs)
        single = [("", "— not in this file —"), *[(h, h) for h in headers]]
        for name in [
            "id_column",
            "name_column",
            "first_name_column",
            "last_name_column",
            "email_column",
            "wages_column",
        ]:
            self.fields[name].choices = single
        self.fields["hours_columns"].choices = [(h, h) for h in headers]


class PayoutRunForm(forms.Form):
    through_year = forms.IntegerField(label="Due in or before", min_value=1900, max_value=2200)
    paid_on = forms.DateField(label="Payment date", widget=forms.DateInput(attrs={"type": "date"}))
    note = forms.CharField(max_length=255, required=False)


class SinglePayoutForm(forms.Form):
    allocation = forms.IntegerField(widget=forms.HiddenInput)
    amount_cents = MoneyField(label="Amount", allow_negative=False)
    paid_on = forms.DateField(label="Payment date", widget=forms.DateInput(attrs={"type": "date"}))
    note = forms.CharField(max_length=255, required=False)


class OpeningBalancesForm(forms.Form):
    file = forms.FileField(
        label="Opening balances (CSV)",
        help_text="Columns: member, year, held, payout_year. Optional: cash, notice.",
    )
    as_of = forms.DateField(label="Balances as of", widget=forms.DateInput(attrs={"type": "date"}))
