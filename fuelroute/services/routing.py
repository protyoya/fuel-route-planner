"""Thin client for the OSRM public routing API (free, no key).

Exactly ONE HTTP request per new origin/destination pair; the result is cached
(file cache by default) so repeating a trip, or opening its map, costs zero
external calls.
"""

import hashlib
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .geo import simplify

METERS_PER_MILE = 1609.344
# Tolerance (degrees, about 150 m) for the geometry sent back to clients.
DISPLAY_TOLERANCE_DEG = 0.0015


class RoutingError(Exception):
    """The routing provider failed or found no road route."""


@dataclass
class Route:
    lat: np.ndarray
    lon: np.ndarray
    distance_miles: float
    duration_hours: float
    from_cache: bool
    display_coords: list  # simplified [[lon, lat], ...] for responses and maps


# Small in-process layer in front of the shared (file) cache so hot routes
# skip disk I/O and unpickling entirely.
_MEMO: "OrderedDict[str, dict]" = OrderedDict()
_MEMO_SIZE = 64


def _from_payload(p: dict, from_cache: bool) -> Route:
    return Route(
        lat=np.asarray(p["lat"]),
        lon=np.asarray(p["lon"]),
        distance_miles=p["distance_miles"],
        duration_hours=p["duration_hours"],
        from_cache=from_cache,
        display_coords=p["display_coords"],
    )


def _remember(key: str, payload: dict):
    _MEMO[key] = payload
    _MEMO.move_to_end(key)
    while len(_MEMO) > _MEMO_SIZE:
        _MEMO.popitem(last=False)


def _cache_key(a: tuple[float, float], b: tuple[float, float]) -> str:
    raw = f"osrm:v1:{a[0]:.5f},{a[1]:.5f}:{b[0]:.5f},{b[1]:.5f}"
    return "route:" + hashlib.sha1(raw.encode()).hexdigest()


def get_route(origin: tuple[float, float], destination: tuple[float, float], session=None) -> Route:
    """origin / destination are (lat, lon)."""
    key = _cache_key(origin, destination)
    cached = _MEMO.get(key) or cache.get(key)
    if cached is not None:
        _remember(key, cached)
        return _from_payload(cached, from_cache=True)

    cfg = settings.FUELROUTE
    url = (
        f"{cfg['OSRM_BASE_URL']}/route/v1/driving/"
        f"{origin[1]:.6f},{origin[0]:.6f};{destination[1]:.6f},{destination[0]:.6f}"
    )
    http = session or requests
    try:
        resp = http.get(
            url,
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
    except requests.RequestException as exc:
        raise RoutingError(f"Routing service unreachable: {exc}") from exc

    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code != 200 or data.get("code") != "Ok" or not data.get("routes"):
        msg = data.get("message") or data.get("code") or f"HTTP {resp.status_code}"
        raise RoutingError(f"No drivable route found ({msg})")

    best = data["routes"][0]
    coords = np.asarray(best["geometry"]["coordinates"], dtype=float)  # [lon, lat]
    payload = {
        "lat": coords[:, 1],
        "lon": coords[:, 0],
        "distance_miles": best["distance"] / METERS_PER_MILE,
        "duration_hours": best["duration"] / 3600.0,
        "display_coords": np.round(simplify(coords, DISPLAY_TOLERANCE_DEG), 5).tolist(),
    }
    cache.set(key, payload, settings.FUELROUTE["ROUTE_CACHE_SECONDS"])
    _remember(key, payload)
    return _from_payload(payload, from_cache=False)


def clear_memo():
    _MEMO.clear()
