from django.contrib import admin

from patronbook.patronage.models import (
    FiscalYear,
    ImportBatch,
    MemberAllocation,
    PatronageRecord,
    Redemption,
    Scenario,
)


@admin.register(FiscalYear)
class FiscalYearAdmin(admin.ModelAdmin):
    list_display = ["year", "start_date", "end_date", "net_margin_cents", "status_label"]
    readonly_fields = ["adopted_scenario", "allocation_entry", "cash_entry", "cash_paid_on"]


@admin.register(PatronageRecord)
class PatronageRecordAdmin(admin.ModelAdmin):
    list_display = ["member", "fiscal_year", "hours", "wages_cents", "included", "source"]
    list_filter = ["fiscal_year", "included", "source"]
    search_fields = ["member__name"]


@admin.register(Scenario)
class ScenarioAdmin(admin.ModelAdmin):
    list_display = ["fiscal_year", "label", "individual_bp", "cash_bp", "retention_years"]


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MemberAllocation)
class MemberAllocationAdmin(ReadOnlyAdmin):
    list_display = [
        "member",
        "fiscal_year",
        "allocated_cents",
        "cash_cents",
        "retained_cents",
        "due_year",
    ]
    list_filter = ["fiscal_year", "notice_type", "is_opening"]
    search_fields = ["member__name"]


@admin.register(Redemption)
class RedemptionAdmin(ReadOnlyAdmin):
    list_display = ["allocation", "amount_cents", "paid_on", "entry"]


@admin.register(ImportBatch)
class ImportBatchAdmin(ReadOnlyAdmin):
    list_display = ["filename", "fiscal_year", "status", "row_count", "uploaded_by", "uploaded_at"]
    exclude = ["content"]
