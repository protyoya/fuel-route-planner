"""Load the pre geocoded reference data (data/stations.csv, data/us_places.csv)
into the database. Idempotent; takes a couple of seconds."""

import csv
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuelroute.models import FuelStation, Place
from fuelroute.services.names import normalize_city
from fuelroute.services.station_index import reset_station_index


class Command(BaseCommand):
    help = "Load geocoded fuel stations and US places into the database."

    @transaction.atomic
    def handle(self, *args, **opts):
        data = settings.DATA_DIR

        FuelStation.objects.all().delete()
        with (data / "stations.csv").open(encoding="utf-8") as fh:
            stations = [
                FuelStation(
                    opis_id=int(r["opis_id"]),
                    name=r["name"],
                    address=r["address"],
                    city=r["city"],
                    state=r["state"],
                    rack_id=int(r["rack_id"]),
                    price=Decimal(r["price"]).quantize(Decimal("0.0001")),
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                    geo_source=r["geo_source"],
                )
                for r in csv.DictReader(fh)
            ]
        FuelStation.objects.bulk_create(stations, batch_size=2000)

        Place.objects.all().delete()
        with (data / "us_places.csv").open(encoding="utf-8") as fh:
            places = [
                Place(
                    name=r["name"],
                    state=r["state"],
                    key=normalize_city(r["name"]),
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                    aland=int(r["aland"]),
                )
                for r in csv.DictReader(fh)
            ]
        Place.objects.bulk_create(places, batch_size=5000)

        reset_station_index()
        self.stdout.write(
            self.style.SUCCESS(f"Loaded {len(stations):,} fuel stations and {len(places):,} places.")
        )
