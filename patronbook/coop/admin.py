from django.contrib import admin

from patronbook.coop.models import Cooperative, Member


@admin.register(Cooperative)
class CooperativeAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Cooperative.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ["name", "member_number", "payroll_id", "email", "status", "user"]
    list_filter = ["status"]
    search_fields = ["name", "preferred_name", "email", "member_number", "payroll_id"]
    raw_id_fields = ["user"]
