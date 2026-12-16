from django.contrib import admin

from patronbook.ledger.models import JournalEntry, JournalLine, LedgerAccount


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "kind", "role", "external_name", "external_code"]
    readonly_fields = ["role", "kind"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    can_delete = False
    readonly_fields = ["account", "member", "amount_cents", "description"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    """Read-only: entries are posted by Patronbook and corrected by reversal."""

    list_display = ["number", "date", "kind", "memo", "fiscal_year", "created_by"]
    list_filter = ["kind", "fiscal_year"]
    search_fields = ["memo"]
    inlines = [JournalLineInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
