from django.db import models


class Item(models.Model):
    name = models.CharField(max_length=120)
    count = models.IntegerField(default=0)


class ExistingItem(models.Model):
    name = models.CharField(max_length=120)

    class Meta:
        managed = False
        db_table = '"dba"."django_pycubrid_existing"'
