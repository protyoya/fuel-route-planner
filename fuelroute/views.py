import json

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import urlencode
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

from .services.geocoding import GeocodingError
from .services.planner import NoFeasiblePlan, TripRequest, plan_trip
from .services.routing import RoutingError


def _parse(request) -> tuple[TripRequest | None, dict | None]:
    if request.method == "POST" and request.body:
        try:
            data = json.loads(request.body)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return None, {"error": "Body must be a JSON object."}
    else:
        data = request.GET

    errors = {}
    start = str(data.get("start", "")).strip()
    finish = str(data.get("finish", "")).strip()
    if not start:
        errors["start"] = "Required. A US city ('Austin, TX'), address, or 'lat,lon'."
    if not finish:
        errors["finish"] = "Required. A US city ('Chicago, IL'), address, or 'lat,lon'."
    raw_pct = data.get("start_fuel_pct", 100)
    try:
        pct = float(raw_pct)
        if not 0 <= pct <= 100:
            raise ValueError
    except (TypeError, ValueError):
        errors["start_fuel_pct"] = "Optional number from 0 to 100 (default 100 = full tank)."
        pct = 100.0
    penalty = None
    raw_penalty = data.get("stop_penalty")
    if raw_penalty not in (None, ""):
        try:
            penalty = float(raw_penalty)
            if not 0 <= penalty <= 1000:
                raise ValueError
        except (TypeError, ValueError):
            errors["stop_penalty"] = "Optional USD amount from 0 to 1000 (0 = strictly cheapest plan)."
    if errors:
        return None, {"error": "Invalid input.", "fields": errors}
    return TripRequest(start=start, finish=finish, start_fuel_pct=pct, stop_penalty=penalty), None


def _run(trip: TripRequest):
    try:
        return plan_trip(trip), 200
    except GeocodingError as exc:
        return {"error": str(exc)}, 400
    except NoFeasiblePlan as exc:
        return {"error": str(exc), **exc.detail}, 422
    except RoutingError as exc:
        return {"error": str(exc)}, 502


@method_decorator(csrf_exempt, name="dispatch")
class RoutePlanView(View):
    """GET /api/v1/route/?start=...&finish=...  or  POST the same as JSON.

    Returns the route geometry (GeoJSON), the cheapest fuel stops, the total
    fuel cost, and a link to an interactive map of the plan."""

    def get(self, request):
        return self._respond(request)

    def post(self, request):
        return self._respond(request)

    def _respond(self, request):
        trip, err = _parse(request)
        if err:
            return JsonResponse(err, status=400)
        body, status = _run(trip)
        if status == 200:
            query = {"start": trip.start, "finish": trip.finish}
            if trip.start_fuel_pct != 100:
                query["start_fuel_pct"] = trip.start_fuel_pct
            if trip.stop_penalty is not None:
                query["stop_penalty"] = trip.stop_penalty
            route_block = body.pop("route")  # keep the bulky geometry last
            body["map_url"] = request.build_absolute_uri(
                reverse("fuelroute:route-map") + "?" + urlencode(query)
            )
            body["route"] = route_block
        return JsonResponse(body, status=status, json_dumps_params={"indent": 2})


class RouteMapView(View):
    """Same plan rendered as an interactive Leaflet map. Reuses the cached
    route, so opening the map makes no additional routing call."""

    def get(self, request):
        trip, err = _parse(request)
        if err:
            return JsonResponse(err, status=400)
        body, status = _run(trip)
        if status != 200:
            return JsonResponse(body, status=status)
        return render(request, "fuelroute/map.html", {"plan": body})


def index(request):
    return JsonResponse(
        {
            "service": "Fuel route planner",
            "endpoints": {
                "plan": "/api/v1/route/?start=New York, NY&finish=Los Angeles, CA",
                "map": "/api/v1/route/map/?start=New York, NY&finish=Los Angeles, CA",
            },
            "params": {
                "start": "US city ('Austin, TX'), street address, or 'lat,lon'",
                "finish": "same as start",
                "start_fuel_pct": "optional, 0 to 100, default 100 (full tank)",
                "stop_penalty": "optional USD charged per stop when optimising, default 5; 0 = strictly cheapest",
            },
        },
        json_dumps_params={"indent": 2},
    )
