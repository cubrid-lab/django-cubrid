"""Models for the live check of foreign keys to a unique column that isn't the primary key."""

from django.db import models


class Country(models.Model):
    code = models.CharField(max_length=2, unique=True)
    name = models.CharField(max_length=40)


class City(models.Model):
    name = models.CharField(max_length=40)
    country = models.ForeignKey(Country, models.CASCADE, to_field="code")
    # Added by a later migration, so ADD COLUMN takes the same path as CREATE TABLE.
    visited_from = models.ForeignKey(
        Country, models.SET_NULL, to_field="code", null=True, related_name="visitors"
    )
