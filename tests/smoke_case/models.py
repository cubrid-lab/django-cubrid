"""Models with mixed-case table and column names for the live check.

CUBRID stores identifiers in lower case, and quoted identifiers are case-insensitive.
"""

from django.db import models


class Owner(models.Model):
    name = models.CharField(max_length=30, db_column="OwnerName")

    class Meta:
        db_table = "Smoke_Case_Owner"


class Item(models.Model):
    label = models.CharField(max_length=60, db_column="ItemLabel", db_index=True)
    owner = models.ForeignKey(Owner, models.CASCADE, db_column="OwnerRef", null=True)
    size = models.IntegerField(db_column="Size_Value", default=0)

    class Meta:
        db_table = "Smoke_Case_Item"
        indexes = [models.Index(fields=["size", "-label"], name="Smoke_Case_Size_Idx")]
        constraints = [
            models.UniqueConstraint(fields=["owner", "label"], name="Smoke_Case_Owner_Label")
        ]
