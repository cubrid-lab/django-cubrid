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


class Writer(models.Model):
    # Created as Author in 0004 and renamed in 0005.
    name = models.CharField(max_length=120)
    email = models.CharField(max_length=100, unique=True)


class Book(models.Model):
    headline = models.CharField(max_length=100)
    author = models.ForeignKey(Writer, models.CASCADE)
    editor = models.ForeignKey(Writer, models.SET_NULL, null=True, related_name="edited_books")
    pages = models.BigIntegerField(default=0)
    isbn = models.CharField(max_length=20, default="")

    class Meta:
        indexes = [models.Index(fields=["headline", "-pages"], name="book_headline_idx")]
        constraints = [
            models.UniqueConstraint(fields=["author", "headline"], name="book_author_headline_uniq")
        ]


class Category(models.Model):
    name = models.CharField(max_length=50)
    parent = models.ForeignKey("self", models.CASCADE, null=True)
