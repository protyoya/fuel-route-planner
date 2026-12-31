"""Process wide, in memory spatial index of fuel stations.

Built once from the database on first use (a few milliseconds for ~6k rows)
and reused by every request, so a request never touches the stations table.
"""

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from fuelroute.models import FuelStation

from .geo import chord_to_miles, miles_to_chord, to_unit_xyz


@dataclass(frozen=True)
class StationIndex:
    ids: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    price: np.ndarray
    xyz: np.ndarray
    records: list[dict]

    def near_route(self, route_tree: cKDTree, route_cum_miles: np.ndarray, corridor_miles: float):
        """For every station within corridor_miles of the route return
        (station position, mile marker along the route, offset from route)."""
        dist, nearest = route_tree.query(
            self.xyz, k=1, distance_upper_bound=float(miles_to_chord(corridor_miles))
        )
        hit = np.isfinite(dist)
        idx = np.nonzero(hit)[0]
        return idx, route_cum_miles[nearest[hit]], chord_to_miles(dist[hit])


_lock = threading.Lock()
_index: StationIndex | None = None


def get_station_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                rows = list(
                    FuelStation.objects.values(
                        "id", "opis_id", "name", "address", "city", "state", "price", "lat", "lon"
                    )
                )
                if not rows:
                    raise RuntimeError("No fuel stations loaded. Run: python manage.py load_stations")
                lat = np.array([r["lat"] for r in rows])
                lon = np.array([r["lon"] for r in rows])
                _index = StationIndex(
                    ids=np.array([r["id"] for r in rows]),
                    lat=lat,
                    lon=lon,
                    price=np.array([float(r["price"]) for r in rows]),
                    xyz=to_unit_xyz(lat, lon),
                    records=rows,
                )
    return _index


def reset_station_index():
    global _index
    with _lock:
        _index = None
