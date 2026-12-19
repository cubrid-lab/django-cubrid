from django.db import models


class Item(models.Model):
    name = models.CharField(max_length=120)
    count = models.IntegerField(default=0)


class ExistingItem(models.Model):
    name = models.CharField(max_length=120)

    class Meta:
        managed = False
        db_table = "django_pycubrid_existing"


class Event(models.Model):
    when = models.DateTimeField()
    day = models.DateField()
    at = models.TimeField()
