"""Vectorised geometry helpers (numpy). Coordinates are (lat, lon) in degrees."""

import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def to_unit_xyz(lat, lon) -> np.ndarray:
    """Project lat/lon onto the unit sphere so that a Euclidean KD tree gives
    correct nearest neighbours anywhere on the globe."""
    lat = np.radians(np.asarray(lat, dtype=float))
    lon = np.radians(np.asarray(lon, dtype=float))
    cos_lat = np.cos(lat)
    return np.column_stack((cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles):
    """Great circle distance in miles -> straight line distance on the unit sphere."""
    return 2.0 * np.sin(np.asarray(miles) / (2.0 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2.0, 0.0, 1.0))


def segment_miles(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Haversine length of each consecutive segment of a polyline."""
    lat_r, lon_r = np.radians(lat), np.radians(lon)
    dlat, dlon = np.diff(lat_r), np.diff(lon_r)
    a = np.sin(dlat / 2) ** 2 + np.cos(lat_r[:-1]) * np.cos(lat_r[1:]) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def densify(lat: np.ndarray, lon: np.ndarray, max_step_miles: float = 0.5):
    """Insert points so no segment is longer than max_step_miles.

    OSRM polylines have long gaps on straight highways; measuring station
    distance to vertices alone would overestimate it there. Returns the new
    lat/lon arrays and the cumulative mileage at every point."""
    seg = segment_miles(lat, lon)
    pieces = np.maximum(1, np.ceil(seg / max_step_miles).astype(int))
    # Fractions 0..1 (exclusive of 1) along every original segment.
    seg_idx = np.repeat(np.arange(len(seg)), pieces)
    offsets = np.arange(pieces.sum()) - np.repeat(np.cumsum(pieces) - pieces, pieces)
    frac = offsets / np.repeat(pieces, pieces)
    new_lat = np.append(lat[seg_idx] + (lat[seg_idx + 1] - lat[seg_idx]) * frac, lat[-1])
    new_lon = np.append(lon[seg_idx] + (lon[seg_idx + 1] - lon[seg_idx]) * frac, lon[-1])
    cum = np.concatenate(([0.0], np.cumsum(segment_miles(new_lat, new_lon))))
    return new_lat, new_lon, cum


def simplify(coords: np.ndarray, tolerance: float) -> np.ndarray:
    """Ramer Douglas Peucker on an (N, 2) array (planar, in degrees). Used only
    to shrink the geometry returned to clients; all maths uses the full line."""
    n = len(coords)
    if n < 3:
        return coords
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            continue
        a, b = coords[start], coords[end]
        pts = coords[start + 1 : end]
        ab = b - a
        norm = np.hypot(*ab)
        if norm == 0:
            dists = np.hypot(*(pts - a).T)
        else:
            dists = np.abs(ab[0] * (pts[:, 1] - a[1]) - ab[1] * (pts[:, 0] - a[0])) / norm
        i = int(np.argmax(dists))
        if dists[i] > tolerance:
            mid = start + 1 + i
            keep[mid] = True
            stack.append((start, mid))
            stack.append((mid, end))
    return coords[keep]
