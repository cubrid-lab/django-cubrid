from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("smoke_app", "0005_schema_changes")]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=50)),
                (
                    "parent",
                    models.ForeignKey(
                        null=True,
                        on_delete=models.CASCADE,
                        to="smoke_app.category",
                    ),
                ),
            ],
        ),
    ]
