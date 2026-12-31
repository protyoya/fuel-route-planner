"""Turn user input into coordinates, preferring zero network calls.

Accepted inputs, tried in order:
  1. "lat,lon"                     e.g. "40.7128,-74.0060"   (no call)
  2. "City, ST" / "City, State"    e.g. "Austin, TX"         (local Census lookup, no call)
  3. anything else                 e.g. "1600 Pennsylvania Ave, Washington DC"
                                   one Nominatim call, cached, restricted to the US
"""

import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from fuelroute.models import Place

from .names import US_STATES, normalize_city, normalize_state

# Contiguous US plus Alaska and Hawaii, generous boxes.
_US_BOXES = [
    (24.0, 50.0, -125.5, -66.0),  # lower 48
    (51.0, 72.0, -180.0, -129.0),  # Alaska
    (18.5, 22.5, -161.0, -154.0),  # Hawaii
]
_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class GeocodingError(Exception):
    """Input could not be resolved to a location in the USA."""


@dataclass
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # coordinates | census | nominatim
    external_call: bool = False

    def as_dict(self):
        return {
            "query": self.query,
            "label": self.label,
            "lat": round(self.lat, 6),
            "lon": round(self.lon, 6),
            "resolved_by": self.source,
        }


def in_usa(lat: float, lon: float) -> bool:
    return any(a <= lat <= b and c <= lon <= d for a, b, c, d in _US_BOXES)


def _lookup_place(city: str, state: str) -> Place | None:
    code = normalize_state(state)
    if not code:
        return None
    return (
        Place.objects.filter(key=normalize_city(city), state=code).order_by("-aland").first()
    )


def _nominatim(query: str, city: str | None = None, state_code: str | None = None) -> Location | None:
    key = "geocode:" + normalize_city(query)
    hit = cache.get(key)
    if hit is not None:
        return Location(query=query, **hit, source="nominatim", external_call=False)
    cfg = settings.FUELROUTE
    try:
        resp = requests.get(
            cfg["NOMINATIM_URL"],
            params=(
                # Structured search when we know city and state: avoids
                # matching a street that happens to share the city's name.
                {"city": city, "state": US_STATES[state_code], "country": "USA"}
                if city and state_code
                else {"q": query, "countrycodes": "us"}
            )
            | {"format": "jsonv2", "limit": 1},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        results = resp.json() if resp.ok else []
    except (requests.RequestException, ValueError):
        results = []
    if not results:
        return None
    r = results[0]
    data = {"label": r.get("display_name", query), "lat": float(r["lat"]), "lon": float(r["lon"])}
    cache.set(key, data, 60 * 60 * 24 * 30)
    return Location(query=query, **data, source="nominatim", external_call=True)


def resolve(query: str) -> Location:
    query = (query or "").strip()
    if not query:
        raise GeocodingError("Location is empty.")

    m = _LATLON.match(query)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if not in_usa(lat, lon):
            raise GeocodingError(f"'{query}' is outside the USA.")
        return Location(query, f"{lat:.5f}, {lon:.5f}", lat, lon, "coordinates")

    parts = [p.strip() for p in query.split(",") if p.strip()]
    city = state_code = None
    if len(parts) >= 2:
        if parts[-1].upper() in {"USA", "US", "UNITED STATES"} and len(parts) >= 3:
            parts = parts[:-1]
        state_part = parts[-1]
        # A trailing ZIP ('Austin, TX 78701') is fine: keep only the state.
        state_part = re.sub(r"\s+\d{5}(-\d{4})?$", "", state_part)
        state_code = normalize_state(state_part)
        if not state_code and re.fullmatch(r"[A-Za-z]{2}", state_part):
            raise GeocodingError(f"'{state_part}' is not a US state; both locations must be in the USA.")
        if state_code and len(parts) == 2:
            city = parts[0]
            place = _lookup_place(city, state_code)
            if place:
                return Location(query, f"{place.name}, {place.state}", place.lat, place.lon, "census")
    elif len(parts) == 1:
        # Bare 'ST' or state name: refuse rather than guess a point.
        if normalize_state(parts[0]):
            raise GeocodingError(f"'{query}' is a whole state; give a city, e.g. 'Austin, TX'.")

    loc = _nominatim(query, city, state_code)
    if not loc:
        raise GeocodingError(f"Could not find '{query}' in the USA.")
    if not in_usa(loc.lat, loc.lon):
        raise GeocodingError(f"'{query}' is outside the USA.")
    return loc


__all__ = ["Location", "GeocodingError", "resolve", "in_usa", "US_STATES"]
