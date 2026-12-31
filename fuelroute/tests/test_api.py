from decimal import Decimal
from unittest import mock

import numpy as np
from django.core.cache import cache
from django.test import TestCase, override_settings

from fuelroute.models import FuelStation, Place
from fuelroute.services.routing import clear_memo
from fuelroute.services.station_index import reset_station_index

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


def fake_osrm_response():
    """A straight road from (35, -100) to (35, -84), about 900 miles."""
    lons = np.linspace(-100, -84, 200)
    coords = [[float(x), 35.0] for x in lons]
    resp = mock.Mock(status_code=200)
    resp.json.return_value = {
        "code": "Ok",
        "routes": [{"distance": 900 * 1609.344, "duration": 13 * 3600, "geometry": {"coordinates": coords}}],
    }
    return resp


@override_settings(CACHES=LOCMEM)
class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Place.objects.create(name="Westville", state="OK", key="westville", lat=35.0, lon=-100.0)
        Place.objects.create(name="Eastville", state="TN", key="eastville", lat=35.0, lon=-84.0)
        rows = [
            (1, "PRICEY STOP", -97.0, "4.50"),  # ~170 mi in
            (2, "CHEAP STOP", -93.0, "2.90"),  # ~395 mi in
            (3, "MID STOP", -89.0, "3.40"),  # ~620 mi in
            (4, "FAR AWAY STOP", -93.0, "1.00"),  # cheap but 300 mi off route
        ]
        for opis, name, lon, price in rows:
            lat = 39.5 if opis == 4 else 35.02
            FuelStation.objects.create(
                opis_id=opis, name=name, address="I-40", city="X", state="OK",
                rack_id=1, price=Decimal(price), lat=lat, lon=lon,
            )

    def setUp(self):
        cache.clear()
        clear_memo()
        reset_station_index()

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_plan_route(self, get):
        get.return_value = fake_osrm_response()
        r = self.client.get(
            "/api/v1/route/", {"start": "Westville, OK", "finish": "Eastville, TN", "stop_penalty": 0}
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(get.call_count, 1)
        self.assertEqual(body["meta"]["external_api_calls"], {"routing": 1, "geocoding": 0})
        stops = body["fuel_stops"]
        # Skips the pricey stop, ignores the cheap one 300 mi off route, fills
        # the tank at the cheap stop (destination is 506 mi away from it) and
        # buys only the small remainder at the mid priced stop.
        self.assertEqual([s["name"] for s in stops], ["CHEAP STOP", "MID STOP"])
        cheap, mid = stops
        self.assertAlmostEqual(cheap["fuel_on_arrival_gallons"] + cheap["gallons_purchased"], 50.0, places=1)
        self.assertLess(mid["gallons_purchased"], 1.0)
        self.assertAlmostEqual(body["summary"]["gallons_purchased"], 40.0, places=1)
        expected = cheap["gallons_purchased"] * 2.9 + mid["gallons_purchased"] * 3.4
        self.assertAlmostEqual(body["summary"]["total_fuel_cost"], expected, places=1)
        self.assertIn("map_url", body)
        self.assertEqual(body["route"]["geometry"]["type"], "LineString")

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_second_request_and_map_use_cache(self, get):
        get.return_value = fake_osrm_response()
        q = {"start": "Westville, OK", "finish": "Eastville, TN"}
        self.client.get("/api/v1/route/", q)
        r = self.client.post("/api/v1/route/", q, content_type="application/json")
        self.assertTrue(r.json()["meta"]["route_from_cache"])
        m = self.client.get("/api/v1/route/map/", q)
        self.assertEqual(m.status_code, 200)
        self.assertContains(m, "CHEAP STOP")
        self.assertEqual(get.call_count, 1)

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_empty_start_tank(self, get):
        get.return_value = fake_osrm_response()
        r = self.client.get(
            "/api/v1/route/", {"start": "Westville, OK", "finish": "Eastville, TN", "start_fuel_pct": 0}
        )
        body = r.json()
        self.assertEqual(r.status_code, 200)
        # Gallons bought + start fuel == gallons burned.
        self.assertAlmostEqual(
            body["summary"]["gallons_purchased"] + body["vehicle"]["start_fuel_gallons"],
            body["summary"]["gallons_used_for_trip"],
            places=1,
        )
        self.assertIn("notes", body)

    def test_validation(self):
        r = self.client.get("/api/v1/route/", {"start": "Westville, OK"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("finish", r.json()["fields"])
        r = self.client.get("/api/v1/route/", {"start": "a", "finish": "b", "stop_penalty": "-3"})
        self.assertIn("stop_penalty", r.json()["fields"])
        r = self.client.get("/api/v1/route/", {"start": "Toronto, ON", "finish": "Eastville, TN"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("not a US state", r.json()["error"])
        r = self.client.get("/api/v1/route/", {"start": "51.5,-0.12", "finish": "Eastville, TN"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("outside the USA", r.json()["error"])

    @mock.patch("fuelroute.services.routing.requests.get")
    def test_stop_penalty_avoids_splash_stop(self, get):
        """With the default penalty the 0.6 gal splash at MID STOP is not worth
        a stop: buying it at CHEAP STOP instead is impossible (tank full), so
        the planner tops up at the pricier stop earlier only if cheaper overall,
        otherwise keeps two stops. Either way the stop count never increases."""
        get.return_value = fake_osrm_response()
        q = {"start": "Westville, OK", "finish": "Eastville, TN"}
        strict = self.client.get("/api/v1/route/", {**q, "stop_penalty": 0}).json()
        default = self.client.get("/api/v1/route/", q).json()
        self.assertLessEqual(default["summary"]["number_of_stops"], strict["summary"]["number_of_stops"])
        self.assertGreaterEqual(default["summary"]["total_fuel_cost"], strict["summary"]["total_fuel_cost"] - 0.01)
