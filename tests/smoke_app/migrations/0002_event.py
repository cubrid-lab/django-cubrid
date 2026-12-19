from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_app", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Event",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("when", models.DateTimeField()),
                ("day", models.DateField()),
                ("at", models.TimeField()),
            ],
        ),
    ]
