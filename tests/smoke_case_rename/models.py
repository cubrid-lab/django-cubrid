"""Models whose migration renames a table and a column by case, then for real.

The index and the foreign key that CreateModel defers must follow both renames.
"""

from django.db import models


class Rack(models.Model):
    label = models.CharField(max_length=30, db_column="title", db_index=True)

    class Meta:
        db_table = "Bar"


class Slot(models.Model):
    rack = models.ForeignKey(Rack, models.CASCADE)
