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


class Typed(models.Model):
    flag = models.BooleanField(null=True)
    small = models.SmallIntegerField(null=True)
    big = models.BigIntegerField(null=True)
    text = models.TextField(null=True)
    amount = models.DecimalField(max_digits=12, decimal_places=4, null=True)
    ratio = models.FloatField(null=True)
    uuid = models.UUIDField(null=True)
    payload = models.BinaryField(null=True)
    elapsed = models.DurationField(null=True)
    positive_small = models.PositiveSmallIntegerField(null=True)
    positive = models.PositiveIntegerField(null=True)
    positive_big = models.PositiveBigIntegerField(null=True)
    address = models.GenericIPAddressField(null=True)
    slug = models.SlugField(null=True)
    path = models.FilePathField(null=True)
