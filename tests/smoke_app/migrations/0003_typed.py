from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_app", "0002_event")]
    operations = [
        migrations.CreateModel(
            name="Typed",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("flag", models.BooleanField(null=True)),
                ("small", models.SmallIntegerField(null=True)),
                ("big", models.BigIntegerField(null=True)),
                ("text", models.TextField(null=True)),
                ("amount", models.DecimalField(decimal_places=4, max_digits=12, null=True)),
                ("ratio", models.FloatField(null=True)),
                ("uuid", models.UUIDField(null=True)),
                ("payload", models.BinaryField(null=True)),
                ("elapsed", models.DurationField(null=True)),
                ("positive_small", models.PositiveSmallIntegerField(null=True)),
                ("positive", models.PositiveIntegerField(null=True)),
                ("positive_big", models.PositiveBigIntegerField(null=True)),
                ("address", models.GenericIPAddressField(null=True)),
                ("slug", models.SlugField(null=True)),
                ("path", models.FilePathField(null=True)),
            ],
        ),
    ]
