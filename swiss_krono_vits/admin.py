from django.contrib import admin

from .models import IssueRequest, Location, Operation, Pallet


class ReadOnlyBusinessAdmin(admin.ModelAdmin):
    """Business state and history cannot be bypassed through technical administration."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)


@admin.register(Pallet)
class PalletAdmin(ReadOnlyBusinessAdmin):
    list_display = ("number", "decor", "state", "location", "sheet_count")
    search_fields = ("number", "decor")


@admin.register(Operation)
class OperationAdmin(ReadOnlyBusinessAdmin):
    list_display = ("pallet", "kind", "actor", "occurred_at")


@admin.register(IssueRequest)
class IssueRequestAdmin(ReadOnlyBusinessAdmin):
    list_display = ("id", "pallet", "target_line", "status", "created_by")


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "kind")

    def get_readonly_fields(self, request, obj=None):
        if obj and (
            obj.pallets.exists()
            or obj.arrivals.exists()
            or obj.departures.exists()
            or obj.target_requests.exists()
        ):
            return ("code", "kind")
        return ()
