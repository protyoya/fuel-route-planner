"""One time, offline preprocessing.

The fuel price file has no coordinates, only a city and state per truck stop.
Geocoding ~6,700 stops through a free web geocoder would take hours (Nominatim
allows one request per second), so instead we join on the US Census Gazetteer
files (public domain, every incorporated place, CDP and county subdivision
with an internal point latitude/longitude).

Outputs (committed to the repo so nobody needs to rerun this):
  data/stations.csv   one row per truck stop with lat/lon
  data/us_places.csv  every US place, used to resolve 'City, ST' inputs
                      locally at request time without calling a geocoder

Usage:
  python manage.py build_reference_data --gazetteer-dir /path/to/gazetteer
"""

import csv
import json
import re
import time
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fuelroute.services.names import US_STATES, normalize_city

# Trailing legal/statistical descriptor in Gazetteer NAME values. Stripped
# exactly once, so 'Dodge City city' becomes 'Dodge City', not 'Dodge'.
_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government|metropolitan government|metro government|"
    r"unified government|urban county|charter township|city|town|village|borough|township|CDP|"
    r"municipality|plantation|zona urbana|comunidad|corporation)$",
    re.IGNORECASE,
)
_CONSOLIDATED = re.compile(r"government|urban county|\(balance\)", re.IGNORECASE)


def _clean_gazetteer_name(name: str) -> list[str]:
    """Return the cleaned name plus, for consolidated city/county governments
    such as 'Nashville-Davidson metropolitan government (balance)', the plain
    city name ('Nashville') as an alias."""
    consolidated = bool(_CONSOLIDATED.search(name))
    name = name.replace("(balance)", "").strip()
    name = _SUFFIX.sub("", name).strip()
    names = [name]
    if consolidated:
        alias = re.split(r"[-/]", name)[0].strip()
        alias = re.sub(r"\s+(county|parish)$", "", alias, flags=re.IGNORECASE)
        if alias and alias != name:
            names.append(alias)
    return names


def _read_gazetteer(path: Path):
    with path.open(encoding="utf-8", errors="replace") as fh:
        reader = csv.reader(fh, delimiter="\t")
        header = [h.strip() for h in next(reader)]
        idx = {h: i for i, h in enumerate(header)}
        for row in reader:
            row = [c.strip() for c in row]
            state = row[idx["USPS"]]
            if state not in US_STATES:
                continue
            for name in _clean_gazetteer_name(row[idx["NAME"]]):
                yield {
                    "name": name,
                    "state": state,
                    "lat": float(row[idx["INTPTLAT"]]),
                    "lon": float(row[idx["INTPTLONG"]]),
                    "aland": int(row[idx["ALAND"]] or 0),
                }


class Command(BaseCommand):
    help = "Geocode the fuel price CSV against the Census Gazetteer (run once, offline)."

    def add_arguments(self, parser):
        parser.add_argument("--gazetteer-dir", required=True, type=Path)
        parser.add_argument(
            "--prices", type=Path, default=settings.DATA_DIR / "fuel-prices-for-be-assessment.csv"
        )
        parser.add_argument(
            "--nominatim-fallback",
            action="store_true",
            help="Geocode the few remaining unmatched cities with Nominatim (1 request/second).",
        )

    def handle(self, *args, **opts):
        gdir: Path = opts["gazetteer_dir"]
        places_file = next(gdir.glob("*Gaz_place_national.txt"), None)
        cousub_file = next(gdir.glob("*Gaz_cousubs_national.txt"), None)
        if not places_file or not cousub_file:
            raise CommandError("Expected *_Gaz_place_national.txt and *_Gaz_cousubs_national.txt")

        # key -> (lat, lon, display name, land area). Places win over county
        # subdivisions; among duplicates keep the largest by land area.
        index: dict[tuple[str, str], tuple[float, float, str, int]] = {}
        places_out = []
        for source_rank, path in enumerate([places_file, cousub_file]):
            seen_this_source = {}
            for p in _read_gazetteer(path):
                key = (normalize_city(p["name"]), p["state"])
                if not key[0]:
                    continue
                if source_rank == 0:
                    places_out.append(p)
                if key in index and key not in seen_this_source:
                    continue  # already provided by a higher priority source
                if key in seen_this_source and seen_this_source[key] >= p["aland"]:
                    continue
                seen_this_source[key] = p["aland"]
                index[key] = (p["lat"], p["lon"], p["name"], p["aland"])
        # Secondary, space-insensitive index: 'La Place' == 'LaPlace', 'Brookpark' == 'Brook Park'.
        nospace: dict[tuple[str, str], tuple[float, float, str, int]] = {}
        for (k, st), v in index.items():
            nospace.setdefault((k.replace(" ", ""), st), v)
        self.stdout.write(f"Gazetteer index: {len(index):,} city/state keys")

        # Read and de-duplicate stations (same OPIS id appears several times;
        # keep the cheapest listing).
        stations: dict[str, dict] = {}
        skipped_non_us = 0
        with opts["prices"].open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                state = row["State"].strip().upper()
                if state not in US_STATES:
                    skipped_non_us += 1
                    continue
                sid = row["OPIS Truckstop ID"].strip()
                price = float(row["Retail Price"])
                if sid in stations and stations[sid]["price"] <= price:
                    continue
                stations[sid] = {
                    "opis_id": int(sid),
                    "name": row["Truckstop Name"].strip(),
                    "address": " ".join(row["Address"].split()),
                    "city": row["City"].strip(),
                    "state": state,
                    "rack_id": int(row["Rack ID"]),
                    "price": price,
                }

        unmatched: dict[tuple[str, str], list[dict]] = {}
        for s in stations.values():
            key = (normalize_city(s["city"]), s["state"])
            hit = index.get(key) or nospace.get((key[0].replace(" ", ""), key[1]))
            if hit:
                s["lat"], s["lon"], s["geo_source"] = hit[0], hit[1], "census"
            else:
                unmatched.setdefault((s["city"], s["state"]), []).append(s)

        self.stdout.write(
            f"Stations: {len(stations):,} US (skipped {skipped_non_us} Canadian rows), "
            f"unmatched cities: {len(unmatched)}"
        )

        # Cities the Census files do not cover (unincorporated communities)
        # come from Nominatim. Results are kept in data/nominatim_cache.json so
        # rebuilding is deterministic and needs no network.
        cache_file = settings.DATA_DIR / "nominatim_cache.json"
        geo_cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
        session = requests.Session()
        session.headers["User-Agent"] = settings.FUELROUTE["HTTP_USER_AGENT"]
        still_missing = []
        for (city, state), group in unmatched.items():
            ck = f"{city}|{state}"
            if ck not in geo_cache and opts["nominatim_fallback"]:
                time.sleep(1.05)  # Nominatim usage policy: max 1 request per second
                try:
                    resp = session.get(
                        "https://nominatim.openstreetmap.org/search",
                        params={"city": city, "state": US_STATES[state], "country": "USA",
                                "format": "jsonv2", "limit": 1},
                        timeout=15,
                    )
                    hits = resp.json() if resp.ok else []
                except requests.RequestException:
                    hits = []
                if hits:
                    geo_cache[ck] = [float(hits[0]["lat"]), float(hits[0]["lon"])]
            if ck in geo_cache:
                for s in group:
                    s["lat"], s["lon"] = geo_cache[ck]
                    s["geo_source"] = "nominatim"
            else:
                still_missing.append(ck)
        cache_file.write_text(json.dumps(dict(sorted(geo_cache.items())), indent=0))
        if still_missing:
            self.stdout.write(f"Not geocoded ({len(still_missing)}): {', '.join(still_missing)}")

        out = settings.DATA_DIR / "stations.csv"
        fields = ["opis_id", "name", "address", "city", "state", "rack_id", "price", "lat", "lon", "geo_source"]
        written = 0
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            for s in sorted(stations.values(), key=lambda x: x["opis_id"]):
                if "lat" not in s:
                    continue
                s["lat"], s["lon"] = round(s["lat"], 6), round(s["lon"], 6)
                w.writerow(s)
                written += 1
        self.stdout.write(self.style.SUCCESS(f"Wrote {written:,} geocoded stations to {out}"))

        out = settings.DATA_DIR / "us_places.csv"
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["name", "state", "lat", "lon", "aland"])
            for p in places_out:
                w.writerow([p["name"], p["state"], round(p["lat"], 5), round(p["lon"], 5), p["aland"]])
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(places_out):,} places to {out}"))
