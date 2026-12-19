from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Owner",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=30, db_column="OwnerName")),
            ],
            options={"db_table": "Smoke_Case_Owner"},
        ),
        migrations.CreateModel(
            name="Item",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("label", models.CharField(max_length=40, db_column="ItemLabel")),
            ],
            options={"db_table": "Smoke_Case_Item"},
        ),
    ]
