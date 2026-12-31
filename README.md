# Fuel Route Planner API

A Django API that takes a start and a finish location in the USA and returns:

* the driving route (GeoJSON) plus an interactive map of it
* the most cost effective places to refuel, for a truck with a **500 mile range** at **10 mpg**
* gallons and dollars at every stop, and the **total money spent on fuel**

It calls the free routing API **once per new trip** (zero times for a repeated trip) and answers
cached trips in about **20 to 30 ms**.

```
GET /api/v1/route/?start=New York, NY&finish=Los Angeles, CA
```

```jsonc
{
  "start":  { "label": "New York, NY", "lat": 40.66271, "lon": -73.93868, "resolved_by": "census" },
  "finish": { "label": "Los Angeles, CA", "lat": 34.01939, "lon": -118.41083, "resolved_by": "census" },
  "summary": { "distance_miles": 2810.5, "duration_hours": 50.26, "number_of_stops": 6,
               "total_fuel_cost": 705.63, "gallons_purchased": 231.04, "gallons_used_for_trip": 281.05,
               "average_price_paid": 3.054, "currency": "USD" },
  "fuel_stops": [
    { "stop_number": 1, "station_id": 72445, "name": "SHEETZ #639", "address": "I-80 Exit 223",
      "city": "Youngstown", "state": "OH", "lat": 41.099095, "lon": -80.645902, "route_mile": 396.1,
      "distance_from_route_miles": 3.8, "price_per_gallon": 3.059, "fuel_on_arrival_gallons": 10.38,
      "gallons_purchased": 35.7, "cost": 109.21 },
    ...
  ],
  "meta": { "external_api_calls": { "routing": 1, "geocoding": 0 }, "route_from_cache": false,
            "timing_ms": { "geocode_and_route": 1348.7, "optimise": 20.6, "total": 1405.5 } },
  "vehicle": { "range_miles": 500, "mpg": 10, "tank_gallons": 50, "start_fuel_gallons": 50 },
  "map_url": "http://127.0.0.1:8000/api/v1/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "route":  { "distance_miles": 2810.5, "duration_hours": 50.26, "geometry": { "type": "LineString", "coordinates": [...] } }
}
```

Keys are ordered for people reading the JSON: the answer first, the bulky route geometry last.

![Map of the New York to Los Angeles plan](docs/map.jpg)

## Quick start

Requires Python 3.12+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations      # loads the pre geocoded stations and US places (2 s)
python manage.py runserver
```

Then open http://127.0.0.1:8000/api/v1/route/map/?start=Chicago,%20IL&finish=Houston,%20TX
or import `postman_collection.json` into Postman. The collection has a **Visualize** tab that draws
the route and stops on a map right inside Postman.

Run the tests (no network needed, OSRM is mocked):

```bash
python manage.py test fuelroute
```

## API

| Method | Path | Description |
|---|---|---|
| `GET` or `POST` | `/api/v1/route/` | Plan a trip, JSON response |
| `GET` | `/api/v1/route/map/` | Same plan as an interactive Leaflet map (reuses the cached route) |
| `GET` | `/` | Self description |

Parameters (query string for GET, JSON body for POST):

| Name | Required | Description |
|---|---|---|
| `start` | yes | `"City, ST"`, `"City, State"`, a street address, or `"lat,lon"` |
| `finish` | yes | same as `start` |
| `start_fuel_pct` | no | Fuel in the tank at the start, 0 to 100. Default `100` (full tank). With `0` the truck is assumed to have just enough to reach the first truck stop on the route. |
| `stop_penalty` | no | Dollars charged per stop **inside the optimisation only** (not in the reported cost). Default `5`. Use `0` for the strictly cheapest plan. |

Errors: `400` invalid input or a location outside the USA, `422` no feasible plan (a stretch of
road longer than the range with no truck stop), `502` routing provider failure.

## How it works

```
request ──► geocode start/finish ──► OSRM route (1 call, cached) ──► match truck stops to route ──► optimise stops ──► JSON / map
            local Census lookup        full polyline                 KD tree over the polyline       exact DP
            (0 calls for "City, ST")
```

### 1. Fuel price data, geocoded once, offline

The provided CSV has no coordinates, only city and state. Geocoding 6,600 stops through a free web
geocoder would take hours at 1 request per second, and would be slow at request time. Instead
`manage.py build_reference_data` joins the CSV against the **US Census Gazetteer** (public domain
coordinates for every incorporated place, CDP and county subdivision). That resolves 96% of
stations; the remaining unincorporated communities were geocoded once with Nominatim and the
results are kept in `data/nominatim_cache.json`, so rebuilding is deterministic and offline.

Result: `data/stations.csv`, 6,620 of the 6,626 US stations with coordinates (Canadian rows are
dropped because routes are US only; duplicate listings of the same OPIS id keep the lowest price).
`manage.py load_stations` loads it into SQLite. Reviewers do not need to rerun the build step.

Because stops are located at their city, a stop counts as "on the route" when its city lies within
**10 miles** of the polyline. If that yields no feasible plan (remote stretches), the corridor widens
to 25 and then 50 miles automatically, and the response says which corridor was used.

### 2. Routing: one call to OSRM

The free public [OSRM](https://project-osrm.org/) server (no API key) returns the full route
geometry and distance in a single request. Results are cached (file cache plus an in process LRU),
so repeating a trip or opening its map makes **no** external call. `meta.external_api_calls` in every
response reports exactly how many calls were made.

Start and finish given as `"City, ST"` are resolved against the local Census place table (32,000
places), so typical requests make **1 external call in total**. Free form addresses fall back to one
Nominatim call each, so the worst case is 3 calls.

### 3. Matching stops to the route

The polyline is densified to 0.5 mile spacing with cumulative mileage, put in a `scipy` KD tree
(on unit sphere coordinates so distances are correct anywhere), and all stations are queried at
once. Each nearby station gets a **route mile marker** and its distance from the route.
This is fully vectorised and takes a few milliseconds.

### 4. Choosing the stops

`fuelroute/services/optimizer.py`. The truck drives a fixed route, can carry at most 500 miles of
fuel, and pays each station's price per gallon. The planner runs an **exact dynamic program** over
(station, fuel in tank) that minimises

```
fuel cost + stop_penalty × number of stops
```

Backward induction: at every station the truck either drives past or stops and fills to any level;
the "fill to any level" choice is a suffix minimum, so each station costs one vectorised numpy pass
over the 2,500 tank levels (0.2 mile resolution). About 450 candidate stations on a coast to coast
route optimise in ~20 ms.

Why the penalty? The strictly cheapest plan (penalty 0) is mathematically optimal but impractical:
for New York to Los Angeles it makes **15 stops**, including buying 1.15 gallons in Omaha to save a
cent before stopping again 12 miles later. A $5 penalty, roughly the value of the time a stop takes,
gives **6 stops** (5 is the physical minimum) for **$7 more** in fuel. Set `stop_penalty=0` to get
the strictly cheapest plan.

The classic greedy for this problem ("buy just enough to reach the next cheaper station, otherwise
fill up", Khuller, Malekian and Mestre 2007) is also implemented as `cheapest_plan_greedy`. Tests
check that the DP with penalty 0, the greedy, and a brute force solver agree on 150 random routes.

## Assumptions

* Range 500 miles, 10 mpg, so a 50 gallon tank. Configurable in `settings.FUELROUTE`.
* The truck starts with a full tank by default and should arrive near empty; it never buys fuel it
  will not burn. A trip under 500 miles therefore needs no stop and costs $0 (the response adds a
  note). Pass `start_fuel_pct=0` to price every gallon of the trip.
* Detour mileage to reach a stop is reported (`distance_from_route_miles`) but not added to the fuel
  burned, since stops are located only to city precision.
* Prices are the ones in the provided file.

## Performance

Measured on a laptop, Django dev server:

| Trip | First request | Repeat request |
|---|---|---|
| New York, NY to Los Angeles, CA (2,811 mi, 6 stops, $705.63) | ~1.4 s (OSRM ~1.3 s) | ~28 ms |
| Seattle, WA to Miami, FL (3,326 mi, 7 stops, $846.66) | ~1.5 s | ~31 ms |
| Chicago, IL to Houston, TX (1,083 mi, 2 stops, $168.70) | ~1.1 s | ~18 ms |

Nearly all first request time is the single OSRM round trip. Station data lives in memory as numpy
arrays, built once per process.

## Project layout

```
config/                      Django settings and root URLs
fuelroute/
  models.py                  FuelStation, Place
  views.py                   JSON API and map view
  services/
    geocoding.py             input -> coordinates (local Census table first)
    routing.py               OSRM client with caching
    geo.py                   vectorised geometry (haversine, densify, simplify)
    station_index.py         in memory station index
    optimizer.py             DP planner and reference greedy
    planner.py               orchestration and response shaping
  management/commands/
    build_reference_data.py  one time offline geocoding of the CSV
    load_stations.py         load data/*.csv into the database
  templates/fuelroute/map.html
  tests/
data/                        provided CSV and generated reference data
postman_collection.json
```
