from django.db import models


class FuelStation(models.Model):
    """A truck stop from the provided price list, geocoded to its city."""

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=7, decimal_places=4, help_text="USD per gallon")
    lat = models.FloatField()
    lon = models.FloatField()
    geo_source = models.CharField(max_length=20, default="census")

    class Meta:
        ordering = ["opis_id"]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"


class Place(models.Model):
    """US Census Gazetteer place, used to resolve 'City, ST' input offline."""

    name = models.CharField(max_length=120)
    state = models.CharField(max_length=2)
    key = models.CharField(max_length=120, help_text="normalised city name")
    lat = models.FloatField()
    lon = models.FloatField()
    aland = models.BigIntegerField(default=0, help_text="land area, used to break ties")

    class Meta:
        indexes = [models.Index(fields=["key", "state"])]

    def __str__(self):
        return f"{self.name}, {self.state}"
