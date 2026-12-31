"""Orchestrates one trip: geocode, route (one external call), match stations to
the route, optimise fuel stops, and shape the response."""

import time
from dataclasses import dataclass

from django.conf import settings
from scipy.spatial import cKDTree

from . import geocoding, routing
from .geo import densify, to_unit_xyz
from .optimizer import Candidate, plan_fuel_stops
from .station_index import get_station_index


class NoFeasiblePlan(Exception):
    def __init__(self, message, detail):
        super().__init__(message)
        self.detail = detail


@dataclass
class TripRequest:
    start: str
    finish: str
    start_fuel_pct: float = 100.0
    stop_penalty: float | None = None  # USD per stop; None -> settings default


def _r(x, n=2):
    return round(float(x), n)


def plan_trip(req: TripRequest) -> dict:
    t0 = time.perf_counter()
    cfg = settings.FUELROUTE
    range_miles, mpg = cfg["VEHICLE_RANGE_MILES"], cfg["VEHICLE_MPG"]
    tank_gallons = range_miles / mpg

    origin = geocoding.resolve(req.start)
    destination = geocoding.resolve(req.finish)
    route = routing.get_route((origin.lat, origin.lon), (destination.lat, destination.lon))
    t_route = time.perf_counter()

    # Dense polyline with cumulative mileage, scaled so the total matches
    # OSRM's own (road network) distance exactly.
    lat, lon, cum = densify(route.lat, route.lon)
    if cum[-1] > 0:
        cum = cum * (route.distance_miles / cum[-1])
    route_tree = cKDTree(to_unit_xyz(lat, lon))
    stations = get_station_index()

    stop_penalty = cfg["STOP_PENALTY_USD"] if req.stop_penalty is None else req.stop_penalty
    start_fuel_miles = range_miles * max(0.0, min(100.0, req.start_fuel_pct)) / 100.0
    plan = corridor = None
    candidates, effective_start = [], start_fuel_miles
    for corridor in cfg["CORRIDOR_MILES"]:
        idx, miles, offsets = stations.near_route(route_tree, cum, corridor)
        candidates = [
            Candidate(mile=float(m), price=float(stations.price[i]), ref=(int(i), float(off)))
            for i, m, off in zip(idx, miles, offsets)
        ]
        effective_start = start_fuel_miles
        if candidates:
            first_mile = min(c.mile for c in candidates)
            if effective_start < first_mile:
                # A truck cannot start with less fuel than it needs to reach a
                # pump; assume just enough to get to the first stop on route.
                effective_start = first_mile
        plan = plan_fuel_stops(
            candidates,
            route.distance_miles,
            range_miles,
            mpg,
            effective_start,
            stop_penalty=stop_penalty,
            resolution_miles=0.2,
        )
        if plan.feasible:
            break

    if not plan.feasible:
        raise NoFeasiblePlan(
            "No fuel plan possible: a stretch of the route has no truck stop within range.",
            {
                "gap_start_mile": _r(plan.gap_start_mile, 1),
                "gap_end_mile": _r(plan.gap_end_mile, 1),
                "max_corridor_miles": corridor,
            },
        )

    stops = []
    for n, p in enumerate(plan.purchases, start=1):
        i, offset = p.candidate.ref
        rec = stations.records[i]
        stops.append(
            {
                "stop_number": n,
                "station_id": rec["opis_id"],
                "name": rec["name"],
                "address": rec["address"],
                "city": rec["city"],
                "state": rec["state"],
                "lat": rec["lat"],
                "lon": rec["lon"],
                "route_mile": _r(p.candidate.mile, 1),
                "distance_from_route_miles": _r(offset, 1),
                "price_per_gallon": _r(p.candidate.price, 3),
                "fuel_on_arrival_gallons": _r(p.fuel_on_arrival_gallons),
                "gallons_purchased": _r(p.gallons),
                "cost": _r(p.cost),
            }
        )

    gallons_used = route.distance_miles / mpg
    start_fuel_gallons = effective_start / mpg

    # Key order is for humans reading the JSON: the answer first, the bulky
    # route geometry (thousands of coordinates) last.
    result = {
        "start": origin.as_dict(),
        "finish": destination.as_dict(),
        "summary": {
            "distance_miles": _r(route.distance_miles, 1),
            "duration_hours": _r(route.duration_hours),
            "number_of_stops": len(stops),
            "total_fuel_cost": _r(plan.total_cost),
            "gallons_purchased": _r(plan.total_gallons),
            "gallons_used_for_trip": _r(gallons_used),
            "average_price_paid": _r(plan.total_cost / plan.total_gallons, 3)
            if plan.total_gallons
            else None,
            "currency": "USD",
        },
        "fuel_stops": stops,
        "meta": {
            "stations_considered": len(candidates),
            "corridor_miles": corridor,
            "external_api_calls": {
                "routing": 0 if route.from_cache else 1,
                "geocoding": int(origin.external_call) + int(destination.external_call),
            },
            "route_from_cache": route.from_cache,
            "timing_ms": {
                "geocode_and_route": _r((t_route - t0) * 1000, 1),
                "optimise": _r((time.perf_counter() - t_route) * 1000, 1),
                "total": _r((time.perf_counter() - t0) * 1000, 1),
            },
        },
        "vehicle": {
            "range_miles": range_miles,
            "mpg": mpg,
            "tank_gallons": tank_gallons,
            "start_fuel_gallons": _r(start_fuel_gallons),
        },
        "optimisation": {
            "objective": "minimise fuel cost + stop_penalty x number of stops",
            "stop_penalty_usd": stop_penalty,
        },
        "route": {
            "distance_miles": _r(route.distance_miles, 1),
            "duration_hours": _r(route.duration_hours),
            "geometry": {
                "type": "LineString",
                "coordinates": route.display_coords,
            },
        },
    }
    notes = []
    if req.start_fuel_pct >= 100 and route.distance_miles <= range_miles:
        notes.append("Trip is within one tank of range, so no fuel stop is needed.")
    if effective_start > start_fuel_miles + 1e-6:
        notes.append(
            f"Starting fuel raised to {effective_start / mpg:.2f} gal, the minimum needed "
            f"to reach the first truck stop on the route (mile {effective_start:.1f})."
        )
    if notes:
        route_block = result.pop("route")
        result["notes"] = notes
        result["route"] = route_block
    return result
