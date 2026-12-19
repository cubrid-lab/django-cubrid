from django.db import models


class Span(models.Model):
    start = models.DateTimeField()
    end = models.DateTimeField()
    day = models.DateField()
    at = models.TimeField()
    length = models.DurationField()
