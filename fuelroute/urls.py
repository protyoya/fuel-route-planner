from django.urls import path

from . import views

app_name = "fuelroute"

urlpatterns = [
    path("", views.index, name="index"),
    path("api/v1/route/", views.RoutePlanView.as_view(), name="route-plan"),
    path("api/v1/route/map/", views.RouteMapView.as_view(), name="route-map"),
]
