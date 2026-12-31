from django.contrib import admin

from .models import FuelStation, Place


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ("opis_id", "name", "city", "state", "price", "geo_source")
    list_filter = ("state", "geo_source")
    search_fields = ("name", "city", "address")


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    list_display = ("name", "state", "lat", "lon")
    list_filter = ("state",)
    search_fields = ("name",)
