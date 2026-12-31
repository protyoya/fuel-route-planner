<div align="center">

<img src="docs/hero.jpg" alt="Fuel Route Planner: New York to Los Angeles in 6 fuel stops for $705.63" width="100%">

# Fuel Route Planner

**The cheapest fuel stops for any truck route in the USA, planned from a single routing call.**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-6.1-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Tests](https://img.shields.io/badge/tests-14%20passing-2ea44f)](#testing)
[![Routing](https://img.shields.io/badge/routing-OSRM-0b6bcb)](https://project-osrm.org/)
[![Maps](https://img.shields.io/badge/maps-Leaflet%20%2B%20OpenStreetMap-199900?logo=leaflet&logoColor=white)](https://leafletjs.com/)

[Quick start](#quick-start) · [API](#api-reference) · [How it works](#how-it-works) · [Performance](#performance) · [Project layout](#project-layout)

</div>

---

## Overview

Give the API a start and a finish anywhere in the USA. It returns the driving route, the most cost
effective truck stops to refuel at for a vehicle with a **500 mile range** at **10 mpg**, the gallons
and dollars at every stop, the **total fuel cost**, and an interactive map of the plan.

<table>
  <tr>
    <td align="center"><h3>1</h3>routing API call per new trip<br><sub>0 for a repeated trip</sub></td>
    <td align="center"><h3>~1.5 s</h3>for a new trip<br><sub>almost all of it the routing call</sub></td>
    <td align="center"><h3>~25 ms</h3>for a cached trip<br><sub>planning included</sub></td>
    <td align="center"><h3>6 stops · $705.63</h3>New York → Los Angeles<br><sub>2,811 miles</sub></td>
  </tr>
</table>

## Demo

<div align="center">
  <img src="docs/demo.gif" alt="The route drawing itself from New York to Los Angeles with numbered fuel stops" width="100%">
</div>

<table>
  <tr>
    <td width="50%"><img src="docs/map.jpg" alt="Interactive map page with stop list and costs"></td>
    <td width="50%"><img src="docs/api-response.jpg" alt="API response in an API client"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Map view</b> · <code>/api/v1/route/map/</code></sub></td>
    <td align="center"><sub><b>JSON response</b> · <code>/api/v1/route/</code></sub></td>
  </tr>
</table>

## Features

- **Cost optimal, and practical.** An exact dynamic program picks where to stop and how much to buy.
  A small per stop cost keeps plans realistic: 6 stops coast to coast instead of 15 stops to save $7.
- **One routing call.** The full route comes from one request to the free OSRM API and is cached,
  so repeating a trip or opening its map costs nothing.
- **No geocoding calls for cities.** `"City, ST"` resolves against 32,000 US Census places stored
  locally. Street addresses fall back to one Nominatim lookup, so a request makes 3 calls at most.
- **All 6,620 US truck stops located.** The price list has no coordinates, so it was geocoded
  once, offline, and the result is committed.
- **A map you can open.** Every response links to a Leaflet map with numbered stops and a cost breakdown.
- **Honest output.** Every response reports exactly how many external calls it made and how long each step took.

## Quick start

Requires **Python 3.12+**.

```bash
git clone https://github.com/protyoya/fuel-route-planner.git
cd fuel-route-planner
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations
python manage.py runserver
```

Then try it:

```bash
curl "http://127.0.0.1:8000/api/v1/route/?start=Chicago,%20IL&finish=Houston,%20TX"
```

Or open the map: <http://127.0.0.1:8000/api/v1/route/map/?start=Chicago,%20IL&finish=Houston,%20TX>

> [!TIP]
> Import [`postman_collection.json`](postman_collection.json) into Postman. Its **Visualize** tab
> draws the route and fuel stops right next to the response.

## API reference

### Endpoints

| Method | Path | Returns |
|---|---|---|
| `GET` · `POST` | `/api/v1/route/` | The fuel plan as JSON |
| `GET` | `/api/v1/route/map/` | The same plan as an interactive map (reuses the cached route) |
| `GET` | `/` | A short description of the service |

### Parameters

Send them as a query string for `GET`, or as a JSON body for `POST`.

| Name | Required | Default | Description |
|---|:---:|:---:|---|
| `start` | ✓ | | `"City, ST"`, `"City, State"`, a street address, or `"lat,lon"` |
| `finish` | ✓ | | Same formats as `start` |
| `start_fuel_pct` | | `100` | Fuel in the tank at the start, 0 to 100. With `0` the truck has just enough to reach the first stop |
| `stop_penalty` | | `5` | Dollars charged per stop **inside the optimization only**. `0` gives the strictly cheapest plan |

### Example

```bash
curl -X POST http://127.0.0.1:8000/api/v1/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
```

<details>
<summary><b>Response</b> (keys are ordered for reading: the answer first, the bulky geometry last)</summary>

```jsonc
{
  "start":  { "query": "New York, NY", "label": "New York, NY", "lat": 40.66271, "lon": -73.93868, "resolved_by": "census" },
  "finish": { "query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.01939, "lon": -118.41083, "resolved_by": "census" },
  "summary": {
    "distance_miles": 2810.5, "duration_hours": 50.26, "number_of_stops": 6,
    "total_fuel_cost": 705.63, "gallons_purchased": 231.04, "gallons_used_for_trip": 281.05,
    "average_price_paid": 3.054, "currency": "USD"
  },
  "fuel_stops": [
    {
      "stop_number": 1, "station_id": 72445, "name": "SHEETZ #639", "address": "I-80 Exit 223",
      "city": "Youngstown", "state": "OH", "lat": 41.099095, "lon": -80.645902,
      "route_mile": 396.1, "distance_from_route_miles": 3.8, "price_per_gallon": 3.059,
      "fuel_on_arrival_gallons": 10.38, "gallons_purchased": 35.7, "cost": 109.21
    }
    // ... 5 more stops
  ],
  "meta": {
    "stations_considered": 459, "corridor_miles": 10.0,
    "external_api_calls": { "routing": 1, "geocoding": 0 },
    "route_from_cache": false,
    "timing_ms": { "geocode_and_route": 1486.5, "optimise": 54.2, "total": 1540.6 }
  },
  "vehicle": { "range_miles": 500.0, "mpg": 10.0, "tank_gallons": 50.0, "start_fuel_gallons": 50.0 },
  "optimisation": { "objective": "minimise fuel cost + stop_penalty x number of stops", "stop_penalty_usd": 5.0 },
  "map_url": "http://127.0.0.1:8000/api/v1/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "route": { "distance_miles": 2810.5, "duration_hours": 50.26, "geometry": { "type": "LineString", "coordinates": [ /* ... */ ] } }
}
```

</details>

### Errors

| Status | When | Example |
|:---:|---|---|
| `400` | Missing or invalid input, or a location outside the USA | `{"error": "'ON' is not a US state; both locations must be in the USA."}` |
| `422` | A stretch of road longer than the range has no truck stop | `{"error": "No fuel plan possible: ...", "gap_start_mile": ..., "gap_end_mile": ...}` |
| `502` | The routing provider failed or found no road route | `{"error": "Routing service unreachable: ..."}` |

## How it works

```mermaid
flowchart LR
    A["Request<br/>start · finish"] --> B["Resolve locations<br/>local Census table"]
    B --> C["OSRM route<br/>1 call · cached"]
    C --> D["Match truck stops<br/>KD tree · 10 mi corridor"]
    D --> E["Choose stops<br/>exact dynamic program"]
    E --> F["JSON plan<br/>+ map link"]
```

<details open>
<summary><b>1. Fuel price data, geocoded once</b></summary>
<br>

The price list has a city and state per truck stop but no coordinates. Geocoding 6,600 stops
through a free web geocoder would take hours at one request per second. Instead,
`manage.py build_reference_data` joins the list against the **US Census Gazetteer** (public domain
coordinates for every incorporated place, CDP and county subdivision). That resolves 96% of
stops. The remaining small unincorporated communities were looked up once with Nominatim, and those
results are kept in `data/nominatim_cache.json` so rebuilding is deterministic and offline.

The output, `data/stations.csv`, covers **6,620 of the 6,626 US stations**. Canadian rows are dropped,
and duplicate listings of the same station keep the lowest price. `manage.py load_stations` loads
it into SQLite in about two seconds, so nobody needs to rerun the build step.

</details>

<details open>
<summary><b>2. Routing: one call to OSRM</b></summary>
<br>

The free public [OSRM](https://project-osrm.org/) server returns the full route geometry and
distance in one request, with no API key. Routes are cached on disk with an in process LRU in front,
so a repeated trip, or its map, makes **no** external call.

</details>

<details open>
<summary><b>3. Matching truck stops to the route</b></summary>
<br>

The route is densified to half mile spacing with cumulative mileage and loaded into a `scipy` KD tree
on unit sphere coordinates, so distances are correct anywhere. All stations are matched in one
vectorized query, and each nearby station gets a **mile marker** along the route. Stops are located
to city precision, so a stop counts as on the route when its city is within **10 miles**. If a
remote stretch has nothing in range, the corridor widens to 25 and then 50 miles automatically.

</details>

<details open>
<summary><b>4. Choosing the stops</b></summary>
<br>

The planner ([`optimizer.py`](fuelroute/services/optimizer.py)) is an **exact dynamic program** over
(station, fuel in tank) that minimizes fuel cost plus a small penalty per stop. Working backwards
from the destination, at each station *i* with price *p<sub>i</sub>* the truck either drives past or fills up
to some level *g*:

```math
V_i(f) = \min\Big( W(f),\;\; \lambda + \min_{g > f}\big[(g - f)\,p_i + W(g)\big] \Big),
\qquad W(g) = V_{i+1}(g - d_i)
```

The inner minimum is a suffix minimum, so each station is one vectorized numpy pass over the tank
levels: a coast to coast route with about 450 candidate stations plans in about 20 ms.

**Why the penalty λ?** The strictly cheapest plan (λ = 0) is optimal but impractical.
For New York to Los Angeles it makes **15 stops**, including buying 1.14 gallons in Omaha to save a
cent and stopping again 12 miles later. The default of $5 per stop gives **6 stops**, the physical
minimum being 5, for **$7 more** in fuel.

The classic greedy for this problem ("buy just enough to reach the next cheaper station, otherwise fill
up", Khuller, Malekian and Mestre, 2007) is kept as `cheapest_plan_greedy`. The tests check that the
DP, the greedy and a brute force solver agree on 150 random routes.

</details>

## Performance

Measured on a laptop with the Django development server.

| Trip | Distance | Stops | Fuel cost | New trip | Repeat |
|---|---:|:---:|---:|---:|---:|
| New York, NY → Los Angeles, CA | 2,811 mi | 6 | $705.63 | ~1.4 s | ~28 ms |
| Seattle, WA → Miami, FL | 3,326 mi | 7 | $846.66 | ~1.5 s | ~31 ms |
| Chicago, IL → Houston, TX | 1,083 mi | 2 | $168.70 | ~1.1 s | ~18 ms |

Nearly all of the new trip time is the single OSRM round trip. Station data lives in memory as numpy
arrays, built once per process.

## Testing

```bash
python manage.py test fuelroute
```

14 tests, no network needed (OSRM is mocked). They cover the optimizer against hand checked cases,
a brute force solver on 150 random routes, the stop penalty, input validation, caching, and the
full API and map views.

## Assumptions

- **Vehicle:** 500 mile range and 10 mpg, so a 50 gallon tank. Configurable in `settings.FUELROUTE`.
- **Starting fuel:** a full tank by default, and the plan never buys fuel it won't burn. A trip under
  500 miles therefore needs no stop and costs $0 (the response says so in a note). Pass
  `start_fuel_pct=0` to price every gallon of the trip.
- **Detours:** each stop's distance from the route is reported but not added to the fuel burned,
  since stops are located to city precision.
- **Prices:** exactly as given in the provided file.

## Project layout

<details>
<summary>Show the tree</summary>

```
config/                        Django settings and root URLs
fuelroute/
├── models.py                  FuelStation, Place
├── views.py                   JSON API and map view
├── services/
│   ├── geocoding.py           input → coordinates (local Census table first)
│   ├── routing.py             OSRM client with caching
│   ├── geo.py                 vectorized geometry (haversine, densify, simplify)
│   ├── station_index.py       in memory station index and KD tree matching
│   ├── optimizer.py           exact DP planner and reference greedy
│   └── planner.py             orchestration and response shaping
├── management/commands/
│   ├── build_reference_data.py   one time offline geocoding of the price list
│   └── load_stations.py          load data/*.csv into the database
├── templates/fuelroute/map.html  Leaflet map page
└── tests/                     optimizer and API tests
data/                          provided price list and generated reference data
docs/                          README images
postman_collection.json        ready to import requests with a map visualizer
```

</details>

## Credits

- Routing by [OSRM](https://project-osrm.org/) · map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors · maps by [Leaflet](https://leafletjs.com/)
- Place coordinates from the [US Census Gazetteer files](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html) · fallback geocoding by [Nominatim](https://nominatim.org/)
- Fuel prices from the file provided with the assessment
