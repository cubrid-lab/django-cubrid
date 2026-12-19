from django.db import models


class Tag(models.Model):
    name = models.CharField(max_length=50, unique=True)


class Person(models.Model):
    name = models.CharField(max_length=50)


class Article(models.Model):
    title = models.CharField(max_length=100)
    # Automatic through table.
    tags = models.ManyToManyField(Tag, related_name="articles")
    # Added in 0002, so the live check can migrate it away and back.
    readers = models.ManyToManyField(Person, related_name="read_articles")


class Club(models.Model):
    name = models.CharField(max_length=50)
    members = models.ManyToManyField(Person, through="Membership", related_name="clubs")


class Membership(models.Model):
    person = models.ForeignKey(Person, models.CASCADE)
    club = models.ForeignKey(Club, models.CASCADE)
    role = models.CharField(max_length=20, default="member")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["person", "club"], name="membership_person_club_uniq")
        ]


class Profile(models.Model):
    person = models.OneToOneField(Person, models.CASCADE, related_name="profile")
    bio = models.CharField(max_length=100, default="")


class Place(models.Model):
    name = models.CharField(max_length=50)


class Restaurant(Place):
    # Multi-table inheritance: place_ptr is a OneToOneField and the primary key.
    serves_pizza = models.BooleanField(default=False)
